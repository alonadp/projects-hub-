"""Авто-мониторинг: раз в N минут пингуем сайты проектов, копим аптайм, шлём алерты подписчикам."""
import asyncio
import logging
import time
from urllib.parse import urlparse

import httpx

from . import config, db, services

log = logging.getLogger("monitor")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ProjectsHubMonitor/1.0)"}
OK_EXTRA = {401, 403, 405, 429}  # антибот-защита отвечает так, но сайт жив


async def probe(client: httpx.AsyncClient, url: str):
    t0 = time.monotonic()
    try:
        r = await client.get(url, timeout=12, follow_redirects=True, headers=HEADERS)
        ms = int((time.monotonic() - t0) * 1000)
        ok = r.status_code < 400 or r.status_code in OK_EXTRA
        host = (urlparse(url).hostname or "").lower()
        if ok and host in ("t.me", "telegram.me"):
            # у существующего юзернейма на странице есть блок с названием
            ok = "tgme_page_title" in r.text
        return ok, ms, r.status_code
    except Exception:
        return False, None, None


async def check_project(client, p: dict, notify=None) -> None:
    ok, ms, code = await probe(client, p["url"])
    now = int(time.time())
    await db.run(
        "INSERT INTO checks(project_id, ts, ok, latency, code) VALUES(?,?,?,?,?)",
        (p["id"], now, int(ok), ms, code),
    )
    online, fails, event = p["online"], 0 if ok else p["fails"] + 1, None
    if ok:
        if online == 0:
            event = "status_up"
        online = 1
    elif fails >= config.FAILS_TO_DOWN and online != 0:
        if online == 1:
            event = "status_down"
        online = 0
    await db.run(
        "UPDATE projects SET online=?, fails=?, last_check=?, last_latency=? WHERE id=?",
        (online, fails, now, ms, p["id"]),
    )
    if event:
        await services.add_event(event, p["id"])
        if notify:
            text = (
                f"🔴 <b>{_esc(p['name'])}</b> не отвечает уже {fails} проверок подряд. Будь осторожен с выводом средств."
                if event == "status_down"
                else f"🟢 <b>{_esc(p['name'])}</b> снова онлайн."
            )
            await notify(await services.favorite_user_ids(p["id"]), text, p["id"])


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


async def check_by_id(project_id: int) -> None:
    p = await db.q1("SELECT * FROM projects WHERE id=?", (project_id,))
    if p:
        async with httpx.AsyncClient() as client:
            await check_project(client, p)


async def loop(notify) -> None:
    await asyncio.sleep(5)
    sem = asyncio.Semaphore(10)

    async def guarded(client, p):
        async with sem:
            try:
                await check_project(client, p, notify)
            except Exception:
                log.exception("check failed for project %s", p["id"])

    while True:
        try:
            projects = await db.q("SELECT * FROM projects WHERE status='approved'")
            async with httpx.AsyncClient() as client:
                await asyncio.gather(*(guarded(client, p) for p in projects))
            await db.run("DELETE FROM checks WHERE ts < ?", (int(time.time()) - 30 * 86400,))
            log.info("checked %d projects", len(projects))
        except Exception:
            log.exception("monitor loop error")
        await asyncio.sleep(config.MONITOR_INTERVAL_MIN * 60)
