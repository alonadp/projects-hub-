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
PROMO_RE = re.compile(r"(?i)(?:промо\s*-?\s*код|promo\s*-?\s*code|promocode|купон|coupon|код)\s*[:\-–—]?\s*[«\"'`]?\s*([A-Za-z0-9_\-]{4,20})\b")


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
                         LEFT JOIN tg_watch w ON w.username=i.username WHERE i.ts>=? ORDER BY i.ts DESC LIMIT 20000""", (since,))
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


async def collect_promos(days: int = 14) -> int:
    """Промокоды из свежих постов: код, ссылка рядом, фрагмент. Считаем, в скольких каналах встретился."""
    since = int(time.time()) - days * DAY
    now = int(time.time())
    found: dict[tuple, dict] = {}
    for r in await db.q("SELECT username, ts, text, links FROM tg_index WHERE ts>=? AND (blob LIKE '%промокод%' OR blob LIKE '%promo%' OR blob LIKE '%купон%') LIMIT 5000", (since,)):
        text = r["text"] or ""
        urls = [u for u in (services.normalize_url(x) for x in ingest.extract_urls(text + " " + (r["links"] or ""))) if _good_url(u)]
        for m in PROMO_RE.finditer(text):
            code = m.group(1)
            if code.lower() in ("promo", "code", "bonus", "free", "http", "https", "telegram", "канал"):
                continue
            service = ingest.url_key(urls[0]) if urls else ""
            f = found.setdefault((code.upper(), service), {"url": urls[0] if urls else "", "chans": set(), "ts": r["ts"],
                                                           "ctx": " ".join(text[max(0, m.start() - 80): m.end() + 80].split())})
            f["chans"].add(r["username"])
            f["ts"] = max(f["ts"], r["ts"])
    for (code, service), f in found.items():
        await db.run("""INSERT INTO promo_codes(code, service, url, context, first_ts, last_ts, chans, src) VALUES(?,?,?,?,?,?,?,?)
                        ON CONFLICT(code, service) DO UPDATE SET last_ts=excluded.last_ts, chans=excluded.chans, context=excluded.context""",
                     (code, service, f["url"], f["ctx"][:220], now, f["ts"], len(f["chans"]), ",".join(sorted(f["chans"]))[:200]))
    return len(found)
