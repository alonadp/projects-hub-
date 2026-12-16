"""Индекс риска скама 0..100 (чем выше, тем опаснее) и ежедневная проверка домена/SSL.
Это эвристика по открытым признакам, а не вердикт: она показывает причины, а не ставит «точный» диагноз."""
import asyncio
import logging
import ssl
import time
from urllib.parse import urlsplit

import httpx

from . import db

log = logging.getLogger("risk")
TWO_PART_TLDS = {"co.uk", "com.au", "co.nz", "com.br", "co.in", "com.ua", "co.za", "com.tr", "org.uk", "co.jp"}
DAY = 86400


def registrable(host: str) -> str:
    parts = host.lower().removeprefix("www.").split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_PART_TLDS:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_web(url: str) -> bool:
    host = urlsplit(url).netloc.lower().removeprefix("www.")
    return bool(host) and host not in ("t.me", "telegram.me") and "." in host


def compute(*, up, down, paid, unpaid, scam, proofs, uptime, online, verified, url, domain_created, ssl_state, ext=None, now=None):
    """→ {"score": 0..100, "level": low|mid|high|unknown, "reasons": [{"t": текст, "bad": bool}]}"""
    now = now or int(time.time())
    pts, why = 0, []
    # жалобы пользователей — самый весомый сигнал
    confirmed = paid + proofs
    bad = unpaid + 2 * scam
    total = confirmed + unpaid + scam
    if total >= 3:
        share = bad / (bad + confirmed) if (bad + confirmed) else 0
        add = round(40 * share)
        if add >= 5:
            pts += add
            why.append((f"{unpaid + scam} из {total} отзывов о выплатах негативные", True))
        elif confirmed >= 3:
            why.append((f"выплаты подтверждены: {confirmed}", False))
    if scam >= 3 and total and scam / total >= 0.4:
        pts += 20
        why.append(("много отметок «скам»", True))
    if proofs >= 3:
        pts -= 15
        why.append((f"пруфов выплат принято: {proofs}", False))
    if verified:
        pts -= 15
        why.append(("проверено командой каталога", False))
    # что пишут в сети и как выглядит канал проекта
    web, tg = (ext or {}).get("web"), (ext or {}).get("tg")
    if web and web["verdict"] == "negative":
        pts += 25
        why.append(("в интернете пишут о проблемах с выплатами", True))
    elif web and web.get("scam_reports", 0) >= 2:
        pts += 12
        why.append((f"в сети есть жалобы: источников {web['scam_reports']}", True))
    elif web and web["verdict"] == "positive" and web.get("positive_reports", 0) >= 2:
        pts -= 8
        why.append(("независимые источники пишут, что проект платит", False))
    if tg and tg.get("age_days") is not None and tg["age_days"] < 30:
        pts += 10
        why.append((f"Telegram-каналу проекта {tg['age_days']} дн.", True))
    # техпризнаки сайта (для Telegram-ботов домена нет)
    if is_web(url):
        if domain_created:
            age = (now - domain_created) // DAY
            if age < 30:
                pts += 25
                why.append((f"домену всего {age} дн.", True))
            elif age < 90:
                pts += 15
                why.append((f"домену {age} дн., он совсем молодой", True))
            elif age < 365:
                pts += 5
                why.append((f"домену {age} дн., меньше года", True))
            elif age >= 3 * 365:
                pts -= 5
                why.append((f"домену больше {age // 365} лет", False))
        if ssl_state == -1:
            pts += 15
            why.append(("проблема с сертификатом HTTPS", True))
        elif url.startswith("http://"):
            pts += 10
            why.append(("сайт без HTTPS", True))
    if online == 0:
        pts += 10
        why.append(("сайт сейчас не отвечает", True))
    elif uptime is not None and uptime < 90:
        pts += 8
        why.append((f"доступность за 7 дней {round(uptime)}%", True))
    if down > up + 2 and down >= 3:
        pts += 5
        why.append(("голосов «против» больше, чем «за»", True))
    score = max(0, min(100, pts))
    data_points = total + up + down
    level = "high" if score >= 55 else "mid" if score >= 25 else "low"
    if data_points < 3 and level == "low":
        level = "unknown"
        why.insert(0, ("пока мало отзывов, оценка предварительная", False))
    return {"score": score, "level": level, "reasons": [{"t": t, "bad": b} for t, b in why][:6]}


# ───────────── сбор данных о домене ─────────────
async def whois_created(client: httpx.AsyncClient, domain: str) -> int:
    """Дата регистрации домена через RDAP (rdap.org перенаправляет к нужному реестру). 0 — не узнали."""
    try:
        r = await client.get(f"https://rdap.org/domain/{domain}", follow_redirects=True, timeout=20)
        if r.status_code != 200:
            return 0
        for ev in r.json().get("events", []):
            if ev.get("eventAction") == "registration":
                from datetime import datetime
                return int(datetime.fromisoformat(ev["eventDate"].replace("Z", "+00:00")).timestamp())
    except Exception:
        log.debug("rdap failed for %s", domain)
    return 0


async def ssl_check(host: str) -> int:
    """1 — сертификат валиден, -1 — проблема, 0 — не удалось проверить (сеть)."""
    try:
        ctx = ssl.create_default_context()
        _, w = await asyncio.wait_for(asyncio.open_connection(host, 443, ssl=ctx, server_hostname=host), 15)
        w.close()
        return 1
    except ssl.SSLError:
        return -1
    except ssl.CertificateError:
        return -1
    except Exception:
        return 0


async def intel_project(pid: int, client: httpx.AsyncClient | None = None) -> None:
    """Обновить возраст домена и SSL одного проекта."""
    p = await db.q1("SELECT id, url, domain_created FROM projects WHERE id=?", (pid,))
    if not p:
        return
    now = int(time.time())
    if not is_web(p["url"]):
        await db.run("UPDATE projects SET intel_ts=? WHERE id=?", (now, pid))
        return
    host = urlsplit(p["url"]).netloc.lower().split(":")[0]
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        created = p["domain_created"] or await whois_created(client, registrable(host))
    finally:
        if own:
            await client.aclose()
    st = await ssl_check(host) if p["url"].startswith("https") else 0
    await db.run("UPDATE projects SET domain_created=?, ssl_state=?, intel_ts=? WHERE id=?", (created, st, now, pid))


async def refresh_intel(limit: int = 60) -> int:
    """Раз в сутки обновляет возраст домена и SSL у проектов, у которых данные старше 7 дней."""
    now = int(time.time())
    rows = await db.q("SELECT id FROM projects WHERE status='approved' AND intel_ts<? ORDER BY intel_ts LIMIT ?",
                      (now - 7 * DAY, limit))
    async with httpx.AsyncClient() as client:
        for p in rows:
            await intel_project(p["id"], client)
            await asyncio.sleep(1)
    return len(rows)
