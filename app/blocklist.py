"""Чёрные списки фишинга и вредоносных сайтов.
1) Phishing.Database (лицензия MIT): список доменов скачивается раз в сутки в базу, проверка мгновенная и без ограничений.
2) Google Safe Browsing (необязательно): бесплатный ключ GSB_KEY, проверка по запросу.
3) abuse.ch URLhaus (необязательно): бесплатный ключ URLHAUS_KEY, проверка по запросу.
Попадание в список — сильный сигнал риска, но не приговор: списки бывают ошибочными, поэтому источник всегда показывается."""
import logging
import re
import time
from urllib.parse import urlsplit

import httpx

from . import config, db

log = logging.getLogger("blocklist")
HOST_RE = re.compile(r"^(?=.{4,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
MAX_BYTES = 60_000_000
REFRESH_EVERY = 20 * 3600


async def refresh(force: bool = False) -> int:
    """Скачать список доменов и заменить им таблицу. → сколько доменов в базе (0 — не удалось). Раз в сутки, повтор при ошибке завтра."""
    meta = await db.q1("SELECT value FROM blocklist_meta WHERE key='ts'")
    if not force and meta and int(meta["value"]) > time.time() - REFRESH_EVERY:
        return -1
    hosts: set[str] = set()
    try:
        async with httpx.AsyncClient(timeout=120, follow_redirects=True, headers={"User-Agent": "RadarappsBot/1.0"}) as c:
            async with c.stream("GET", config.BLOCKLIST_URL) as r:
                r.raise_for_status()
                size = 0
                async for line in r.aiter_lines():
                    size += len(line) + 1
                    if size > MAX_BYTES:
                        break
                    h = line.strip().lower()
                    if HOST_RE.match(h):
                        hosts.add(h)
    except Exception:
        log.warning("blocklist download failed", exc_info=True)
        return 0
    if len(hosts) < 1000:  # слишком мало: скорее всего ошибка источника, старый список не трогаем
        log.warning("blocklist too small (%d), keeping the old one", len(hosts))
        return 0
    conn = db._db
    await conn.execute("DELETE FROM blocklist")
    batch = list(hosts)
    for i in range(0, len(batch), 50_000):
        await conn.executemany("INSERT OR IGNORE INTO blocklist(host) VALUES(?)", [(h,) for h in batch[i:i + 50_000]])
    await conn.execute("INSERT INTO blocklist_meta(key,value) VALUES('ts',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(int(time.time())),))
    await conn.execute("INSERT INTO blocklist_meta(key,value) VALUES('n',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(len(hosts)),))
    await conn.commit()
    log.info("blocklist updated: %d domains", len(hosts))
    return len(hosts)


def _suffixes(host: str) -> list[str]:
    parts = host.lower().strip(".").removeprefix("www.").split(".")
    return [".".join(parts[i:]) for i in range(len(parts) - 1)]  # от полного хоста до домена второго уровня


async def local_hit(host: str) -> str | None:
    """Хост или его родительский домен есть в списке → найденная запись."""
    for cand in _suffixes(host):
        if await db.q1("SELECT 1 FROM blocklist WHERE host=?", (cand,)):
            return cand
    return None


async def gsb_hit(url: str) -> bool | None:
    if not config.GSB_KEY:
        return None
    body = {"client": {"clientId": "radarapps", "clientVersion": "1.0"},
            "threatInfo": {"threatTypes": ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE", "POTENTIALLY_HARMFUL_APPLICATION"],
                           "platformTypes": ["ANY_PLATFORM"], "threatEntryTypes": ["URL"], "threatEntries": [{"url": url}]}}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post("https://safebrowsing.googleapis.com/v4/threatMatches:find", params={"key": config.GSB_KEY}, json=body)
        r.raise_for_status()
        return bool(r.json().get("matches"))
    except Exception:
        log.info("safe browsing failed", exc_info=True)
        return None


async def urlhaus_hit(host: str) -> bool | None:
    if not config.URLHAUS_KEY:
        return None
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post("https://urlhaus-api.abuse.ch/v1/host/", data={"host": host}, headers={"Auth-Key": config.URLHAUS_KEY})
        r.raise_for_status()
        d = r.json()
        return d.get("query_status") == "ok" and int(d.get("url_count") or 0) > 0
    except Exception:
        log.info("urlhaus failed", exc_info=True)
        return None


async def check(url: str) -> dict:
    """→ {"hit": bool, "sources": ["Phishing.Database", "Google Safe Browsing", ...], "ts": время}. Пустые источники — не нашли."""
    host = (urlsplit(url).hostname or "").lower()
    src = []
    if host and await local_hit(host):
        src.append("Phishing.Database")
    if host and await gsb_hit(url):
        src.append("Google Safe Browsing")
    if host and await urlhaus_hit(host):
        src.append("abuse.ch URLhaus")
    return {"hit": bool(src), "sources": src, "ts": int(time.time())}
