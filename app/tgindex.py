"""Своя база постов из публичных Telegram-каналов.
Telegram сам ищет только в каналах, где состоит аккаунт. Публичные каналы можно читать и без вступления (как в веб-просмотре),
поэтому мы копируем последние посты нужных каналов (/watch или автопоиск) и раз в несколько часов догоняем новые. Проверка проекта потом ищет упоминания в этой базе мгновенно и без лимитов."""
import asyncio
import logging
import time

from . import config, db

log = logging.getLogger("tgindex")
KEEP_DAYS = 180
BACKFILL = 300
_watched: set[str] = set()


def norm(u: str) -> str:
    u = (u or "").strip().lower().replace("https://", "").replace("http://", "")
    for pre in ("t.me/", "telegram.me/", "@"):
        if u.startswith(pre):
            u = u[len(pre):]
    return u.split("/")[0].split("?")[0]


async def load_watched() -> None:
    _watched.clear()
    _watched.update(r["username"] for r in await db.q("SELECT username FROM tg_watch WHERE status='ok'"))


async def count() -> int:
    r = await db.q1("SELECT COUNT(*) c FROM tg_watch WHERE status='ok'")
    return r["c"] if r else 0


def _links(m) -> str:
    out = [getattr(e, "url", "") or "" for e in (getattr(m, "entities", None) or [])]
    rm = getattr(m, "reply_markup", None)
    for row in getattr(rm, "rows", []) or []:
        out += [getattr(b, "url", "") or "" for b in row.buttons]
    return " ".join(x for x in out if x)


async def store(username: str, m) -> bool:
    text = getattr(m, "message", "") or ""
    links = _links(m)
    if not (text or links) or not getattr(m, "id", None):
        return False
    ts = int(m.date.timestamp()) if getattr(m, "date", None) else int(time.time())
    await db.run("INSERT OR REPLACE INTO tg_index(username, mid, ts, text, links, blob) VALUES(?,?,?,?,?,?)",
                 (username, m.id, ts, text[:4000], links[:1000], (text + " " + links).lower()[:5000]))
    return True


async def on_new_message(event) -> None:
    """Обработчик новых постов: сохраняем, если канал в нашем списке."""
    try:
        chat = await event.get_chat()
        u = (getattr(chat, "username", None) or "").lower()
        if u in _watched:
            await store(u, event.message)
    except Exception:
        log.exception("tgindex handler")


async def add_channel(client, raw: str, join: bool = False) -> tuple[bool, str]:
    """Скопировать последние посты публичного канала. Вступать не нужно: публичные каналы читаются как в веб-просмотре.
    join=True вступает, тогда новые посты приходят сразу. Возвращает (получилось, пояснение)."""
    from telethon import errors
    from telethon.tl.functions.channels import JoinChannelRequest
    u = norm(raw)
    if not u or u.startswith("+"):
        return False, "нужна публичная ссылка вида @канал"
    now = int(time.time())
    try:
        ent = await client.get_entity(u)
        if not (getattr(ent, "broadcast", False) or getattr(ent, "megagroup", False)):
            await db.run("INSERT OR REPLACE INTO tg_watch VALUES(?,?,?,?,?,?)", (u, "", 0, "skip", now, "не канал"))
            return False, "это не канал и не чат"
        if join and getattr(ent, "left", True):
            await client(JoinChannelRequest(ent))
        n = 0
        async for m in client.iter_messages(ent, limit=BACKFILL):
            n += await store(u, m)
        await db.run("INSERT OR REPLACE INTO tg_watch VALUES(?,?,?,?,?,?)",
                     (u, (getattr(ent, "title", "") or "")[:80], int(getattr(ent, "participants_count", 0) or 0), "ok", now, None))
        _watched.add(u)
        return True, f"{n} постов"
    except errors.FloodWaitError as ex:
        raise
    except Exception as ex:
        await db.run("INSERT OR REPLACE INTO tg_watch VALUES(?,?,?,?,?,?)", (u, "", 0, "error", now, str(ex)[:150]))
        return False, str(ex)[:100]


async def add_many(client, raws: list[str], pause: float = 6.0) -> list[tuple[str, bool, str]]:
    """Добавляет каналы по очереди с паузами; при FloodWait останавливается."""
    from telethon import errors
    res = []
    for r in raws:
        try:
            ok, msg = await add_channel(client, r)
        except errors.FloodWaitError as ex:
            res.append((r, False, f"Telegram просит подождать {ex.seconds} с, остановилась"))
            break
        res.append((r, ok, msg))
        await asyncio.sleep(pause)
    return res


async def discover(client, max_new: int | None = None, keywords: list[str] | None = None) -> list[str]:
    """Ищет публичные каналы по ключевым словам и добавляет новые (до WATCH_PER_RUN за раз, всего до WATCH_MAX)."""
    from telethon.tl.functions.contacts import SearchRequest
    max_new = config.WATCH_PER_RUN if max_new is None else max_new
    room = config.WATCH_MAX - await count()
    todo = min(max_new, room)
    if todo <= 0:
        return []
    known = {r["username"] for r in await db.q("SELECT username FROM tg_watch")}
    cand: list[tuple[int, str]] = []
    for kw in (keywords or config.WATCH_KEYWORDS):
        try:
            res = await client(SearchRequest(q=kw, limit=20))
        except Exception:
            log.warning("discover search failed for %s", kw, exc_info=True)
            continue
        for ch in getattr(res, "chats", []):
            u = (getattr(ch, "username", None) or "").lower()
            if (u and u not in known and getattr(ch, "broadcast", False) and not getattr(ch, "scam", False)
                    and not getattr(ch, "fake", False) and (getattr(ch, "participants_count", 0) or 0) >= 1000):
                cand.append((int(getattr(ch, "participants_count", 0) or 0), u))
                known.add(u)
        await asyncio.sleep(2)
    cand.sort(reverse=True)
    added = []
    for res_ in await add_many(client, [u for _, u in cand[:todo]]):
        if res_[1]:
            added.append(res_[0])
    return added


async def refresh_all(client, per_channel: int = 200, pause: float = 1.5) -> int:
    """Догоняет новые посты во всех каналах базы без вступления. Возвращает, сколько постов добавлено."""
    from telethon import errors
    added = 0
    for r in await db.q("SELECT w.username, COALESCE((SELECT MAX(mid) FROM tg_index i WHERE i.username=w.username), 0) last FROM tg_watch w WHERE w.status='ok'"):
        try:
            ent = await client.get_entity(r["username"])
            async for m in client.iter_messages(ent, min_id=r["last"], limit=per_channel):
                added += await store(r["username"], m)
        except errors.FloodWaitError as ex:
            log.warning("refresh: flood wait %s s, stop", ex.seconds)
            break
        except Exception as ex:
            log.warning("refresh %s failed: %s", r["username"], ex)
            await db.run("UPDATE tg_watch SET err=? WHERE username=?", (str(ex)[:150], r["username"]))
        await asyncio.sleep(pause)
    return added


async def search(needles: list[str], limit: int = 500) -> list[dict]:
    """Посты из базы, где встречается любое из слов (подстрока, без учёта регистра)."""
    out, seen = [], set()
    for n in needles:
        n = (n or "").lower()
        if not n:
            continue
        esc = n.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        for r in await db.q("SELECT username, mid, ts, text, links, (SELECT subs FROM tg_watch w WHERE w.username=tg_index.username) subs FROM tg_index WHERE blob LIKE ? ESCAPE '\\' ORDER BY ts DESC LIMIT ?", (f"%{esc}%", limit)):
            k = (r["username"], r["mid"])
            if k in seen:
                continue
            seen.add(k)
            out.append({"text": r["text"] or "", "links": r["links"] or "", "url": f"https://t.me/{r['username']}/{r['mid']}", "chan": f"@{r['username']}", "ts": r["ts"], "subs": r["subs"] or 0})
    return out


async def cleanup() -> int:
    await db.run("DELETE FROM tg_index WHERE ts<?", (int(time.time()) - KEEP_DAYS * 86400,))
    r = await db.q1("SELECT COUNT(*) c FROM tg_index")
    return r["c"] if r else 0


async def quota(client) -> str:
    """Сколько осталось бесплатных запросов поиска по всем постам Telegram."""
    from telethon.tl.functions.channels import CheckSearchPostsFloodRequest
    try:
        fl = await client(CheckSearchPostsFloodRequest(query="test"))
        return f"бесплатных запросов сегодня: {getattr(fl, 'remains', '?')} из {getattr(fl, 'total_daily', '?')}"
    except Exception:
        return "лимит поиска узнать не удалось"
