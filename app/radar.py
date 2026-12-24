"""Радар: находит новые проекты и промокоды в постах каналов из базы (tgindex).
Проект становится кандидатом, если его ссылка встречается в нескольких разных каналах за неделю (или в одном крупном).
Кандидаты проходят тот же разбор, что и посты из твоих каналов (ingest): ИИ или правила, подстановка твоей реф-ссылки,
очередь модерации. Промокоды собираются отдельно, список для админа в /promo."""
import logging
import re
import time
from urllib.parse import urlsplit

from . import config, db, ingest, services

log = logging.getLogger("radar")
DAY = 86400
EARN_RE = re.compile(r"заработ|выплат|вывод|выводи|платит|бонус|bonus|реферал|referral|airdrop|аирдроп|эйрдроп|тап|майн|mining|задани|промокод|promo|бесплатн|free|reward|награ", re.I)
SKIP_HOSTS = ("youtube.com", "youtu.be", "instagram.com", "twitter.com", "x.com", "vk.com", "facebook.com", "tiktok.com", "google.com", "apple.com",
              "play.google.com", "telegra.ph", "wikipedia.org", "github.com", "t.co", "bit.ly", "discord.gg", "discord.com", "reddit.com", "medium.com",
              "binance.com", "bybit.com", "okx.com", "coinmarketcap.com", "coingecko.com", "tonviewer.com", "tonscan.org", "ton.org", "telegram.org")
KEY_RE = re.compile(r"(?i)промо\s*-?\s*код\w*|promo\s*-?\s*code\w*|promocode|promo|купон\w*|coupon|\bcodes?\b|\bкод\w*|вводи\w*|введи\w*|активир\w*|по коду|use code|with code|bonus code")
TOKEN_RE = re.compile(r"[`«\"'“‘(\[]?\s*([A-Za-zА-Яа-я0-9][A-Za-zА-Яа-я0-9_\-]{3,23})\s*[`»\"'”’)\]]?")
STOP = {"promo", "code", "codes", "bonus", "free", "http", "https", "telegram", "канал", "промокод", "промо", "купон", "coupon", "bonus", "кода", "коды", "вводи", "введи", "ввести", "всех",
        "тоже", "есть", "будет", "можно", "после", "через", "только", "нужно", "ссылка", "ссылке", "ссылку", "первый", "новый", "новая", "бонус", "бесплатно", "регистрации", "регистрация",
        "активируй", "активировать", "получи", "получить", "скидка", "скидку", "скидки", "работает", "действует", "действителен", "никаких", "каждый", "выплата", "выплаты", "чтобы", "когда"}
DATE_RE = re.compile(r"(?i)(?:до|until|till|expires?|действует до|valid until)\s+(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?|\d{1,2}\s+[а-яa-z]{3,9})")
REWARD_RE = re.compile(r"(?i)(\+?\s?\d[\d\s.,]*\s?(?:\$|usdt|usd|ton|тон|₽|руб|грн|₴|%|звезд\w*|stars?|монет\w*|coins?|токен\w*))")


def find_codes(text: str) -> list[dict]:
    """Коды из текста поста. Берём слово сразу после слова-маркера («промокод», «код», «use code»…) в пределах 40 символов:
    код — это либо КАПС/с цифрами, либо слово в кавычках/обратных апострофах. Простые слова без этих признаков не принимаем."""
    out, seen = [], set()
    for m in KEY_RE.finditer(text or ""):
        tail = text[m.end(): m.end() + 60]
        tail = re.sub(r"^[\s:：\-–—=→>\u200b]+", "", tail)
        for t in TOKEN_RE.finditer(tail[:45]):
            tok, raw = t.group(1), t.group(0)
            quoted = bool(re.search(r"[`«\"'“‘]", raw[:2]))
            low = tok.lower()
            if low in STOP or tok.isdigit() or len(tok) < 4:
                continue
            has_digit = any(ch.isdigit() for ch in tok)
            caps = tok.upper() == tok and any(ch.isalpha() for ch in tok)
            mixed = any(ch.isupper() for ch in tok[1:]) and any(ch.islower() for ch in tok)
            if not (has_digit or caps or mixed or quoted):
                continue
            if re.fullmatch(r"[А-Яа-я]+", tok) and not (caps or quoted):
                continue
            if tok.upper() not in seen:
                seen.add(tok.upper())
                ctx = " ".join(text[max(0, m.start() - 90): m.end() + 120].split())
                dm, rm = DATE_RE.search(text), REWARD_RE.search(ctx)
                out.append({"code": tok, "ctx": ctx, "until": dm.group(1) if dm else "", "reward": rm.group(1).strip() if rm else ""})
            break  # первый подходящий токен после маркера
    return out


SENTENCE_RE = re.compile(r"(?i)обновлен|запущен|новый|новая|сегодня|доступн|!|\?")


def _nice_name(name: str, url: str) -> str:
    """Название из первой строки поста часто выходит фразой («Сегодня запущен новый проект…»): тогда берём имя из ссылки."""
    if len(name) <= 28 and len(name.split()) <= 3 and not SENTENCE_RE.search(name):
        return name
    p = urlsplit(url)
    h = (p.hostname or "").lower().removeprefix("www.")
    if h in ("t.me", "telegram.me"):
        h = p.path.strip("/").split("/")[0]
        h = re.sub(r"(?i)_?bot$", "", h) or h
        return h[:40]
    return h.split(".")[0][:40] or name[:40]


def _good_url(u: str) -> bool:
    p = urlsplit(u)
    h = (p.hostname or "").lower().removeprefix("www.")
    if not h or "." not in h or any(h == d or h.endswith("." + d) for d in SKIP_HOSTS):
        return False
    if h in ("t.me", "telegram.me"):
        seg = p.path.strip("/").split("/")[0]
        # нужен бот или мини-приложение; простые каналы и приглашения сюда не берём
        return bool(seg) and not seg.startswith("+") and (seg.lower().endswith("bot") or "start" in p.query.lower() or "/" in p.path.strip("/"))
    return True


async def collect(days: int = 7) -> dict[str, dict]:
    """Ссылки на проекты из свежих постов базы: ключ → {url, chans, posts, subs}."""
    since = int(time.time()) - days * DAY
    out: dict[str, dict] = {}
    rows = await db.q("""SELECT i.username, i.ts, i.text, i.links, COALESCE(w.subs, 0) subs FROM tg_index i
                         LEFT JOIN tg_watch w ON w.username=i.username WHERE i.ts>=? AND i.username NOT IN (SELECT username FROM deal_channels) ORDER BY i.ts DESC LIMIT 20000""", (since,))
    for r in rows:
        text = r["text"] or ""
        blob = text + " " + (r["links"] or "")
        if not EARN_RE.search(text):
            continue
        for u in {services.normalize_url(x) for x in ingest.extract_urls(blob)}:
            if not _good_url(u):
                continue
            c = out.setdefault(ingest.url_key(u), {"url": u, "chans": set(), "posts": [], "subs": 0})
            c["chans"].add(r["username"])
            c["subs"] = max(c["subs"], r["subs"])
            c["posts"].append(text)
    return out


async def run(limit: int | None = None) -> dict:
    """→ {"candidates": [...], "created": n}. Новые проекты уходят в очередь модерации, админам приходят карточки."""
    from .bot import notify_admins_ingested
    limit = config.RADAR_PER_RUN if limit is None else limit
    cands = await collect()
    known = {ingest.url_key(p["url"]) for p in await db.q("SELECT url FROM projects WHERE status IN ('approved','pending')")}
    seen = {r["key"] for r in await db.q("SELECT key FROM radar_seen")}
    fresh = [(k, c) for k, c in cands.items()
             if k not in known and k not in seen and (len(c["chans"]) >= config.RADAR_MIN_CHANS or c["subs"] >= 20000)]
    fresh.sort(key=lambda kc: (len(kc[1]["chans"]), kc[1]["subs"]), reverse=True)
    created, shown = 0, []
    now = int(time.time())
    for k, c in fresh[:limit]:
        text = max(c["posts"], key=len)
        res = await ingest.ingest(text, [c["url"]], f"радар: {len(c['chans'])} кан.")
        await db.run("INSERT OR REPLACE INTO radar_seen(key, ts, mentions) VALUES(?,?,?)", (k, now, len(c["posts"])))
        shown.append({"url": c["url"], "chans": len(c["chans"]), "status": res["status"]})
        if res["status"] == "created":
            created += 1
            pr = await db.q1("SELECT name, url FROM projects WHERE id=?", (res["pid"],))
            nn = _nice_name(pr["name"], c["url"])
            if nn != pr["name"]:
                await db.run("UPDATE projects SET name=? WHERE id=?", (nn, res["pid"]))
            await db.run("INSERT OR REPLACE INTO radar_pid(pid, chans, ts) VALUES(?,?,?)", (res["pid"], len(c["chans"]), now))
            await notify_admins_ingested(res)
    await collect_promos()
    return {"candidates": shown, "found": len(fresh), "created": created}


async def queue() -> list[dict]:
    """Кандидаты радара, ждущие решения."""
    rows = await db.q("""SELECT p.id, p.name, p.category, p.short_desc, p.url, r.chans, r.ts FROM radar_pid r
                         JOIN projects p ON p.id=r.pid WHERE p.status='pending' ORDER BY r.ts DESC, r.chans DESC LIMIT 50""")
    return [dict(r) for r in rows]


async def collect_promos(days: int = 21) -> int:
    """Промокоды из свежих постов базы: код, сервис (ссылка в посте), срок, награда, в скольких каналах встретился."""
    since = int(time.time()) - days * DAY
    now = int(time.time())
    found: dict[tuple, dict] = {}
    rows = await db.q("""SELECT username, ts, text, links FROM tg_index WHERE ts>=? AND (blob LIKE '%код%' OR blob LIKE '%promo%' OR blob LIKE '%купон%'
                         OR blob LIKE '%coupon%' OR blob LIKE '%code%') AND username NOT IN (SELECT username FROM deal_channels) ORDER BY ts DESC LIMIT 20000""", (since,))
    for r in rows:
        text = r["text"] or ""
        urls = [u for u in (services.normalize_url(x) for x in ingest.extract_urls(text + " " + (r["links"] or ""))) if _good_url(u)]
        for c in find_codes(text):
            service = ingest.url_key(urls[0]) if urls else ""
            f = found.setdefault((c["code"], service), {"url": urls[0] if urls else "", "chans": set(), "ts": r["ts"], "ctx": c["ctx"], "until": c["until"], "reward": c["reward"]})
            f["chans"].add(r["username"])
            f["ts"] = max(f["ts"], r["ts"])
            f["until"] = f["until"] or c["until"]
            f["reward"] = f["reward"] or c["reward"]
    for (code, service), f in found.items():
        ctx = (f["ctx"] + (f" | до {f['until']}" if f["until"] else "") + (f" | {f['reward']}" if f["reward"] else ""))[:260]
        await db.run("""INSERT INTO promo_codes(code, service, url, context, first_ts, last_ts, chans, src) VALUES(?,?,?,?,?,?,?,?)
                        ON CONFLICT(code, service) DO UPDATE SET last_ts=excluded.last_ts, chans=excluded.chans, context=excluded.context""",
                     (code, service, f["url"], ctx, now, f["ts"], len(f["chans"]), ",".join(sorted(f["chans"]))[:200]))
    return len(found)
