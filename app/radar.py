"""Радар: находит новые проекты и промокоды в постах каналов из базы (tgindex).
Проект становится кандидатом, если его ссылка встречается в нескольких разных каналах за неделю (или в одном крупном).
Кандидаты проходят тот же разбор, что и посты из твоих каналов (ingest): ИИ или правила, подстановка твоей реф-ссылки,
очередь модерации. Промокоды собираются отдельно, список для админа в /promo."""
import asyncio
from datetime import datetime
import logging
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from . import config, db, ingest, services

log = logging.getLogger("radar")
DAY = 86400
EARN_RE = re.compile(r"заработ|выплат|вывод|выводи|платит|бонус|bonus|реферал|referral|airdrop|аирдроп|эйрдроп|тап|майн|mining|задани|промокод|promo|бесплатн|free|reward|награ", re.I)
SKIP_HOSTS = ("youtube.com", "youtu.be", "instagram.com", "twitter.com", "x.com", "vk.com", "facebook.com", "tiktok.com", "google.com", "apple.com",
              "play.google.com", "telegra.ph", "wikipedia.org", "github.com", "t.co", "bit.ly", "discord.gg", "discord.com", "reddit.com", "medium.com",
              "binance.com", "bybit.com", "okx.com", "coinmarketcap.com", "coingecko.com", "tonviewer.com", "tonscan.org", "ton.org", "telegram.org")
PROMO_DAYS = 14
KEY_RE = re.compile(r"(?i)(?<![\w-])(?:промо[\s-]*код(?:ом|у|а)?|промо|промокод|промик\w*|"
                    r"подар(?:очн|унк\w*)\w*\s+код|бонусн\w*\s+код|код\s+(?:активац\w*|бонуса|подарка)|"
                    r"(?:promo|gift|redeem|bonus|voucher|discount|coupon|reward)[\s-]*code|promocode|"
                    r"купон|coupon|voucher|promo|(?:use|enter|with)\s+code|код|code)(?![\w-])")
TOKEN_RE = re.compile(r"(?P<quote>[`«\"'“‘])?(?P<code>[A-Za-zА-Яа-яІіЇїЄєҐґ0-9][A-Za-zА-Яа-яІіЇїЄєҐґ0-9_-]{2,31})(?![\w-])")
QUALIFIER = re.compile(r"(?i)^\s*(?:для\s+(?:(?:моих|наших|всех)\s+)?(?:подписчик\w*|вас|читател\w*)|"
                       r"for\s+(?:subscribers|followers|everyone|you)|"
                       r"на\s+\d+[.,]?\d*\s*(?:активац\w*|\$?[A-Za-z]{2,8}|звезд\w*|монет\w*))"
                       r"\s*[:：!—–=]+\s*")
DAILY_CIPHER = re.compile(r"(?i)(?:шифр\s+(?:на\s+сегодня|дня)|ежедневн\w*\s+шифр|daily\s+cipher(?:\s+code)?)"
                          r"[\s:：=→>\-–—`«\"'🎁🔑🔐]*([0-9]{6})(?![0-9])")
PRIVATE_CODE = re.compile(r"(?i)verification|authentication|security|password|one[- ]time|login|otp|подтверждени|авторизаци|парол|входа|підтвердженн|авторизаці")
STOP = {"promo", "code", "codes", "bonus", "free", "http", "https", "telegram", "канал", "промокод", "промо", "купон", "coupon", "bonus", "кода", "коды", "вводи", "введи", "ввести", "всех",
        "тоже", "есть", "будет", "можно", "после", "через", "только", "нужно", "ссылка", "ссылке", "ссылку", "первый", "новый", "новая", "бонус", "бесплатно", "регистрации", "регистрация",
        "активируй", "активировать", "получи", "получить", "скидка", "скидку", "скидки", "работает", "действует", "действителен", "никаких", "каждый", "выплата", "выплаты", "чтобы", "когда",
        "для", "на", "код", "gift", "redeem", "voucher", "discount", "reward", "here", "available", "invalid", "expired", "new", "your", "the", "for", "and", "copy", "enter", "click", "none", "null", "used", "active", "inactive", "valid", "official", "soon", "only", "please", "usd", "usdt", "ton", "sol", "btc", "eth", "uah", "руб"}
DATE_RE = re.compile(r"(?i)(?:до|until|till|expires?|действует до|valid until)\s+(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?|\d{1,2}\s+[а-яa-z]{3,9})")
REWARD_RE = re.compile(r"(?i)(\+?\s?\d[\d\s.,]*\s?(?:\$|usdt|usd|ton|тон|₽|руб|грн|₴|%|звезд\w*|stars?|монет\w*|coins?|токен\w*))")


def find_codes(text: str) -> list[dict]:
    """Ищем только первый токен после явного маркера, а не слово где-то в абзаце."""
    out, seen = [], set()
    for m in KEY_RE.finditer(text or ""):
        before = text[max(0, m.start() - 36):m.start()]
        tail = text[m.end():m.end() + 80]
        # Исключаем коды входа/подтверждения, даже если они встретились в публичном посте.
        if PRIVATE_CODE.search(before + " " + tail[:30]):
            continue
        qualifier = QUALIFIER.match(tail)
        if qualifier:
            tail = tail[qualifier.end():]
        sep = re.match(r"^[\s:：\-–—=→>\u200b🎁🎟🔥✨👉✅🔑]*", tail)
        rest = tail[sep.end():]
        t = TOKEN_RE.match(rest)
        if not t:
            continue
        tok, quoted = t.group("code"), bool(t.group("quote"))
        low = tok.lower()
        after = rest[t.end():]
        explicit = bool(qualifier) or any(x in sep.group(0) for x in (":", "：", "="))
        if low in STOP or after.startswith(("/", "@")) or re.match(r"\.[A-Za-z0-9]", after):
            continue
        if tok.isdigit():
            if not (6 <= len(tok) <= 12 and (explicit or quoted)) or re.match(r"(?i)^\s*(?:[$€₽%]|usdt|usd|ton|sol|грн|руб|stars?\b)", after):
                continue
        else:
            has_digit = any(ch.isdigit() for ch in tok)
            caps = tok.isupper()
            mixed = any(ch.isupper() for ch in tok[1:]) and any(ch.islower() for ch in tok)
            if not (has_digit or caps or mixed or quoted or (explicit and len(tok) >= 4 and tok.isascii())):
                continue
        if tok.upper() in seen:
            continue
        seen.add(tok.upper())
        ctx = " ".join(text[max(0, m.start() - 90):m.end() + 120].split())
        dm, rm = DATE_RE.search(ctx), REWARD_RE.search(ctx)
        out.append({"code": tok, "ctx": ctx, "until": dm.group(1) if dm else "", "reward": rm.group(1).strip() if rm else ""})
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
    known = {ingest.url_key(p["url"]) for p in await db.q("SELECT url FROM projects WHERE status IN ('approved','pending','archived')")}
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
        shown.append({"url": (await ingest.apply_ref(c["url"]))[0], "chans": len(c["chans"]), "status": res["status"]})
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


async def collect_promos(days: int = PROMO_DAYS) -> int:
    """Промокоды из свежих постов базы: код, сервис (ссылка в посте), срок, награда, в скольких каналах встретился."""
    since = int(time.time()) - days * DAY
    now = int(time.time())
    found: dict[tuple, dict] = {}
    rows = await db.q("""SELECT username, mid, ts, text, links FROM tg_index WHERE ts>=? AND (blob LIKE '%код%' OR blob LIKE '%promo%' OR blob LIKE '%купон%'
                         OR blob LIKE '%coupon%' OR blob LIKE '%code%' OR blob LIKE '%промо%' OR blob LIKE '%voucher%') AND username NOT IN (SELECT username FROM deal_channels) ORDER BY ts DESC LIMIT 20000""", (since,))
    for r in rows:
        text = r["text"] or ""
        urls = [u for u in (services.normalize_url(x) for x in ingest.extract_urls(text + " " + (r["links"] or ""))) if _good_url(u)]
        # Не угадываем сервис, когда пост ссылается сразу на несколько проектов.
        targets = {ingest.url_key(u): ingest.strip_ref(u)[0] for u in urls}
        service, target_url = next(iter(targets.items())) if len(targets) == 1 else ("", "")
        username = r["username"]
        if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_]{4,32}", username) or r["mid"] <= 0:
            continue
        source = f"https://t.me/{username}/{r['mid']}"
        for c in find_codes(text):
            f = found.setdefault((c["code"], service), {"url": target_url, "source": source, "chans": set(), "ts": r["ts"], "ctx": c["ctx"], "until": c["until"], "reward": c["reward"]})
            f["chans"].add(r["username"])
            f["ts"] = max(f["ts"], r["ts"])
            f["until"] = f["until"] or c["until"]
            f["reward"] = f["reward"] or c["reward"]
    for (code, service), f in found.items():
        ctx = (f["ctx"] + (f" | до {f['until']}" if f["until"] else "") + (f" | {f['reward']}" if f["reward"] else ""))[:260]
        await db.run("""INSERT INTO promo_codes(code, service, url, context, first_ts, last_ts, chans, src) VALUES(?,?,?,?,?,?,?,?)
                        ON CONFLICT(code, service) DO UPDATE SET last_ts=excluded.last_ts, chans=excluded.chans, context=excluded.context, url=excluded.url, src=excluded.src""",
                     (code, service, f["url"], ctx, now, f["ts"], len(f["chans"]), f["source"]))
    return len(found)


async def promo_list(limit: int = 30) -> list[dict]:
    """Только свежие находки с прямой ссылкой на пост после строгого извлечения."""
    rows = await db.q("""SELECT code, service, url, context, chans, last_ts, src AS source
                         FROM promo_codes WHERE last_ts>=? AND src LIKE 'https://t.me/%'
                         ORDER BY last_ts DESC, chans DESC LIMIT ?""",
                      (int(time.time()) - PROMO_DAYS * DAY, limit))
    return [dict(r) for r in rows]


def promo_query(raw: str) -> tuple[str, list[str], re.Pattern]:
    """Поиск по названиям и точным Telegram-адресам, без смешения именованных Mini Apps."""
    from .identity import telegram_target
    q = " ".join((raw or "").strip().split())
    if not 3 <= len(q) <= 80:
        raise ValueError("Введи название приложения или @бот (3–80 символов)")
    low = q.lower()
    compact_pattern = None
    if low.startswith(("t.me/", "telegram.me/", "https://t.me/", "https://telegram.me/", "http://t.me/", "http://telegram.me/")):
        target = telegram_target(services.normalize_url(q))
        if not target:
            raise ValueError("Не похоже на ссылку приложения Telegram")
        handle = target.removeprefix("t.me/")
        aliases = [target, "telegram.me/" + handle]
        if "/" not in handle:
            aliases += ["@" + handle, handle]
    elif low.startswith("@"):
        handle = low[1:]
        if not re.fullmatch(r"[a-z0-9_]{3,64}", handle):
            raise ValueError("Некорректный @бот")
        aliases = [handle, "@" + handle]
    else:
        if not any(ch.isalnum() for ch in q):
            raise ValueError("Введи название приложения")
        compact = re.sub(r"[\s_-]+", "", low)
        aliases = list(dict.fromkeys([low] + ([compact] if len(compact) >= 4 and compact != low else [])))
        if 4 <= len(compact) <= 50 and compact.isalnum():
            compact_pattern = r"[\s_-]*".join(re.escape(ch) for ch in compact)
            if not compact.endswith("bot"):
                aliases += [compact + "bot", compact + "_bot"]
                compact_pattern += r"(?:[\s_-]*bot)?"

    # Границы слова и пути предотвращают совпадение с чужим app2, похожим на app.
    patterns = [re.escape(a) for a in sorted(aliases, key=len, reverse=True)]
    if compact_pattern:
        patterns.append(compact_pattern)
    rx = re.compile(r"(?<![\w])(?:" + "|".join(patterns) + r")(?![\w/])", re.I)
    return q, aliases, rx


def _human_query(q: str, needles: list[str]) -> str:
    """Для @gift_kombat_bot — gift kombat; для именованных app не убираем путь."""
    if q.startswith("@"):
        return re.sub(r"[_-]+", " ", re.sub(r"_?bot$", "", q[1:], flags=re.I)).strip()
    if needles[0].startswith("t.me/"):
        handle = needles[0].removeprefix("t.me/")
        if "/" not in handle:
            return re.sub(r"[_-]+", " ", re.sub(r"_?bot$", "", handle, flags=re.I)).strip()
        return handle
    return q


def _parse_preview(html: str) -> list[dict]:
    """Разбираем реальные отдельные публичные посты Telegram, не поисковый сниппет."""
    from bs4 import BeautifulSoup
    rows = []
    soup = BeautifulSoup(html, "lxml")
    for post in soup.select(".tgme_widget_message[data-post]"):
        ident = post.get("data-post") or ""
        if not re.fullmatch(r"[A-Za-z0-9_]{4,32}/[0-9]+", ident):
            continue
        body = post.select_one(".tgme_widget_message_text")
        stamp = post.select_one("time[datetime]")
        if not body or not stamp:
            continue
        try:
            ts = int(datetime.fromisoformat(stamp["datetime"].replace("Z", "+00:00")).timestamp())
        except (KeyError, ValueError, TypeError):
            continue
        links = [a.get("href") for a in body.select("a[href]")]
        links.extend(a.get("href") for a in post.select(".tgme_widget_message_inline_button[href]"))
        rows.append({"text": body.get_text("\n", strip=True)[:4000],
                     "links": " ".join(u for u in links if isinstance(u, str))[:1500],
                     "url": f"https://t.me/{ident}", "chan": "@" + ident.split("/")[0], "ts": ts})
    return rows


def _preview_url(raw: str) -> str:
    """Только публичные страницы Telegram из выдачи; сохраняем параметры поиска."""
    try:
        p = urlsplit(raw)
    except (ValueError, TypeError):
        return ""
    if p.scheme not in ("http", "https") or p.hostname not in ("t.me", "telegram.me"):
        return ""
    parts = p.path.strip("/").split("/")
    if parts and parts[0] == "s":
        parts = parts[1:]
    if not parts or not re.fullmatch(r"[A-Za-z0-9_]{4,32}", parts[0]):
        return ""
    if parts[0].lower().endswith("bot"):
        return ""
    query = {k: v[0][:150] for k, v in parse_qs(p.query).items() if k in ("q", "before", "after") and v}
    if len(parts) == 2 and parts[1].isdigit():
        query["before"] = str(int(parts[1]) + 1)
    return f"https://t.me/s/{parts[0]}" + ("?" + urlencode(query) if query else "")


async def _web_promo_posts(q: str, needles: list[str]) -> tuple[list[dict], int]:
    """Резерв: веб-поиск публичных Telegram-каналов, затем чтение исходных постов."""
    from . import siteinfo, webintel
    term = _human_query(q, needles).replace('"', '')[:80]
    queries = [f'site:t.me/s "{term}" промокод OR промо OR шифр',
               f'site:t.me/s "{term}" promo code OR gift code OR daily cipher',
               f'site:t.me/s {term} промокод']
    async def find(query):
        try:
            return await asyncio.wait_for(webintel._search(query), 12)
        except Exception:
            return []
    result_sets = await asyncio.gather(*(find(query) for query in queries))
    urls = []
    for results in result_sets:
        for item in results:
            if not isinstance(item, dict):
                continue
            u = _preview_url(item.get("href") or item.get("url") or "")
            if u and u not in urls:
                urls.append(u)
    # Ограничиваем число страниц, работаем параллельно и не зависим от платного поиска.
    async def read(url):
        try:
            html = await asyncio.wait_for(siteinfo.fetch_html(url), 12)
            return _parse_preview(html) if html else []
        except Exception:
            return []
    lists = await asyncio.gather(*(read(url) for url in urls[:6]))
    return [row for page in lists for row in page], min(len(urls), 6)


async def _normalized_posts(q, now):
    """Дополнительно ищем в локальной базе название без пробелов/дефисов/подчёркиваний."""
    if q.startswith("@") or "/" in q:
        return []
    compact = re.sub(r"[\s_-]+", "", q.lower())
    if len(compact) < 4 or not compact.isalnum():
        return []
    rows = await db.q("""SELECT username, mid, ts, text, links FROM tg_index
                         WHERE ts>=? AND replace(replace(replace(blob, ' ', ''), '_', ''), '-', '') LIKE ?
                         ORDER BY ts DESC LIMIT 500""",
                      (now - PROMO_DAYS * DAY, f"%{compact}%"))
    return [{"text": r["text"] or "", "links": r["links"] or "", "url": f"https://t.me/{r['username']}/{r['mid']}",
             "chan": "@" + r["username"], "ts": r["ts"]} for r in rows]


def _daily_codes(text):
    """Игровой шифр отдельно от промокодов, только явный шестизначный Daily Cipher."""
    out = []
    for m in DAILY_CIPHER.finditer(text or ""):
        if PRIVATE_CODE.search(text[max(0, m.start()-30):m.end()+10]):
            continue
        out.append({"code": m.group(1), "ctx": " ".join(text[max(0,m.start()-90):m.end()+100].split()), "kind": "cipher"})
    return out


PROMO_NETWORK_TIMEOUT = 25


def _consume_search_task(task):
    if not task.cancelled():
        try:
            task.exception()
        except Exception:
            pass


async def search_promos(raw: str, limit: int = 30, *, public: bool = True, web: bool = True) -> dict:
    """Отдаём готовые локальные находки сразу; сеть нужна только при пустом результате."""
    local = await _search_promos(raw, limit, public=False, web=False)
    if not public or local["promos"]:
        return local
    work = asyncio.create_task(_search_promos(raw, limit, public=True, web=web))
    try:
        done, _ = await asyncio.wait({work}, timeout=PROMO_NETWORK_TIMEOUT)
        if work in done:
            return work.result()
        log.info("promo network search timed out; returning local result")
        return {**local, "public_attempted": True, "network_timeout": True}
    except Exception:
        log.warning("promo network search failed; returning local result", exc_info=True)
        return {**local, "public_attempted": True, "network_timeout": True}
    finally:
        if not work.done():
            work.cancel()
            work.add_done_callback(_consume_search_task)


async def _search_promos(raw: str, limit: int = 30, *, public: bool = True, web: bool = True) -> dict:
    """Ищем свежие коды по запросу во всей базе, а не только в последних 30 находках."""
    from . import tgindex, userbot, webintel
    q, needles, rx = promo_query(raw)
    now = int(time.time())
    msgs = await tgindex.search(needles, limit=500)
    msgs.extend(await _normalized_posts(q, now))
    web_task = asyncio.create_task(_web_promo_posts(q, needles)) if public and web else None
    searched_public = False
    web_pages = 0
    try:
        if public and userbot.CLIENT:
            searched_public = True
            # Только публичные посты и только бесплатные запросы, без вступления в каналы.
            term = _human_query(q, needles)
            for marker in ("промокод", "code"):
                try:
                    raw_msgs = await asyncio.wait_for(webintel._public_posts(userbot.CLIENT, f"{term} {marker}", free_only=True), 8)
                    for text, links, username, mid, _cid, ts in raw_msgs:
                        if username and re.fullmatch(r"[A-Za-z0-9_]{4,32}", username) and mid > 0:
                            msgs.append({"text": text, "links": links, "url": f"https://t.me/{username}/{mid}", "chan": f"@{username}", "ts": ts})
                except Exception:
                    log.info("optional public promo search unavailable", exc_info=True)
        if web_task:
            try:
                web_rows, web_pages = await web_task
                msgs.extend(web_rows)
            except Exception:
                log.info("web promo search unavailable", exc_info=True)
    finally:
        if web_task and not web_task.done():
            web_task.cancel()
            web_task.add_done_callback(_consume_search_task)
    found, seen = {}, set()
    checked = 0
    for row in sorted(msgs, key=lambda m: m.get("ts") or 0, reverse=True):
        ts, source = row.get("ts") or 0, row.get("url") or ""
        if ts < now - PROMO_DAYS * DAY or not re.fullmatch(r"https://t\.me/[A-Za-z0-9_]{4,32}/[0-9]+", source) or source in seen:
            continue
        seen.add(source)
        text = row.get("text") or ""
        blob = text + " " + (row.get("links") or "")
        if not rx.search(blob):
            continue
        checked += 1
        targets = {ingest.url_key(u): ingest.strip_ref(u)[0] for u in
                   (services.normalize_url(x) for x in ingest.extract_urls(blob)) if _good_url(u)}
        # Если пост рекламирует разные приложения, не присваиваем коду случайный проект.
        if len(targets) > 1:
            continue
        service, url = next(iter(targets.items())) if targets else ("", "")
        direct = bool(service and rx.search(service))
        for c in find_codes(text) + _daily_codes(text):
            kind = c.get("kind", "promo")
            if kind == "cipher" and ts < now - 30 * 3600:
                continue
            if not direct and not rx.search(c["ctx"]):
                continue
            # Явная ссылка на другой сервис вызывает неоднозначность.
            if service and not direct:
                continue
            k = (c["code"], service, kind)
            f = found.setdefault(k, {"code": c["code"], "kind": kind, "service": service, "url": url, "context": c["ctx"][:260],
                                    "last_ts": ts, "source": source, "channels": set(),
                                    "match": "Ссылка совпала" if direct else "Название рядом с кодом"})
            f["channels"].add(row.get("chan") or source.split("/")[3])
    items = []
    for f in found.values():
        f["chans"] = len(f.pop("channels"))
        items.append(f)
    items.sort(key=lambda f: (f["last_ts"], f["chans"]), reverse=True)
    return {"query": q, "promos": items[:limit], "checked": checked, "public_attempted": searched_public, "web_pages": web_pages}
