"""Bounded, read-only artwork cache for public Telegram project profiles."""
import asyncio
import re
import time
from collections import OrderedDict
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from .identity import telegram_target

LIMIT = 512 * 1024
CACHE_LIMIT = 128
CACHE_OK = 12 * 3600
CACHE_MISS = 15 * 60
_cache = OrderedDict()
_gate = asyncio.Semaphore(4)


def public_profile(*urls):
    for raw in urls:
        try:
            target = telegram_target(raw or "")
            if target:
                name = target.split("/")[1]
                if name not in {"s", "share", "joinchat", "addstickers", "proxy"}:
                    return name
        except (ValueError, IndexError):
            continue
    return ""


def picture_url(page):
    soup = BeautifulSoup(page, "lxml")
    meta = soup.find("meta", attrs={"property": "og:image"})
    raw = str(meta.get("content", "")) if meta else ""
    try:
        u = urlsplit(raw)
        # Only Telegram's public image CDN, not arbitrary URLs supplied by a page.
        if (u.scheme == "https" and u.port in (None, 443)
                and not u.username and not u.password
                and re.fullmatch(r"cdn[0-9]+\.telesco\.pe", u.hostname or "")):
            return raw
    except ValueError:
        pass
    return ""


async def _read(client, url, kind):
    async with client.stream("GET", url) as r:
        if r.status_code != 200:
            return b"", ""
        content_type = r.headers.get("content-type", "").split(";")[0].lower()
        if content_type not in kind:
            return b"", ""
        data = bytearray()
        async for chunk in r.aiter_bytes():
            data.extend(chunk)
            if len(data) > LIMIT:
                return b"", ""
        return bytes(data), content_type


async def _fetch(name):
    async with httpx.AsyncClient(timeout=4, follow_redirects=False, trust_env=False) as client:
        page, _ = await _read(client, "https://t.me/" + name, {"text/html"})
        if not page:
            return None
        image = picture_url(page)
        if not image:
            return None
        body, media = await _read(client, image, {"image/jpeg", "image/png", "image/webp"})
        if not body:
            return None
        # No SVG/HTML or mismatched data from the remote server.
        if not (media == "image/jpeg" and body.startswith(b"\xff\xd8\xff")
                or media == "image/png" and body.startswith(b"\x89PNG\r\n\x1a\n")
                or media == "image/webp" and body.startswith(b"RIFF") and body[8:12] == b"WEBP"):
            return None
        return body, media


async def artwork(name):
    async with _gate:
        now = time.monotonic()
        old = _cache.get(name)
        if old and old[0] > now:
            _cache.move_to_end(name)
            return old[1]
        try:
            value = await asyncio.wait_for(_fetch(name), 9)
        except (httpx.HTTPError, asyncio.TimeoutError, ValueError):
            value = None
        _cache[name] = (now + (CACHE_OK if value else CACHE_MISS), value)
        _cache.move_to_end(name)
        while len(_cache) > CACHE_LIMIT:
            _cache.popitem(last=False)
        return value
