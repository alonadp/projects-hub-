"""Индекс риска скама 0..100 (чем выше, тем опаснее) и ежедневная проверка домена/SSL.
Это эвристика по открытым признакам, а не вердикт: она показывает причины, а не ставит «точный» диагноз."""
import asyncio
import json
import logging
import re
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


def age_text(days: int) -> str:
    if days < 60:
        return f"{days} дн."
    if days < 730:
        return f"{days // 30} мес."
    y, m = divmod(days, 365)
    m //= 30
    return f"{y} г." + (f" {m} мес." if m else "")


def domain_info(url: str, created: int, now: int | None = None) -> dict | None:
    """Блок «домен» для интерфейса: хост, дата регистрации, возраст. None для Telegram-ссылок."""
    if not is_web(url):
        return None
    now = now or int(time.time())
    host = registrable(urlsplit(url).netloc.lower().split(":")[0])
    if not created:
        return {"host": host, "created": 0, "age_days": None, "age": None}
    days = max(0, (now - created) // DAY)
    return {"host": host, "created": created, "age_days": days, "age": age_text(days)}


def compute(*, up, down, paid, unpaid, scam, proofs, uptime, online, verified, url, domain_created, ssl_state, ext=None, now=None, open_data=False, page=None, bl=None):
    """→ {"score": 0..100, "level": low|mid|high|unknown, "reasons": [{"t": текст, "bad": bool}]}"""
    now = now or int(time.time())
    pts, why = 0, []
    # жалобы пользователей — самый весомый сигнал
    confirmed = paid + proofs
    bad = unpaid + 2 * scam
    people = max(paid, proofs)  # человек с принятым пруфом уже есть среди «платит»: в счётчиках не считаем его дважды
    total = people + unpaid + scam
    if total >= 3:
        share = bad / (bad + confirmed) if (bad + confirmed) else 0
        add = round(40 * share)
        if add >= 5:
            pts += add
            why.append((f"{unpaid + scam} из {total} отзывов о выплатах негативные", True))
        elif people >= 3:
            why.append((f"выплаты подтверждены: {people}", False))
    if scam >= 3 and total and scam / total >= 0.4:
        pts += 20
        why.append(("много отметок «скам»", True))
    if proofs >= 3:
        pts -= 15
        why.append((f"пруфов выплат принято: {proofs}", False))
    if verified:
        why.append(("есть отметка модерации каталога; она не уменьшает риск", False))
    # чёрные списки фишинга и вредоносных сайтов: самый сильный сигнал
    if bl and bl.get("hit"):
        pts += 60
        why.append(("сайт найден в списках фишинга или вредоносных сайтов: " + ", ".join(bl.get("sources") or []), True))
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
    # доказательства выплат и источники: реклама вместо независимых данных
    tp = (web or {}).get("tg_posts") or {}
    if tp.get("found", 0) >= 5 and tp.get("promo", 0) / tp["found"] >= 0.8 and tp.get("neg", 0) == 0:
        pts += 8
        why.append((f"про проект пишут почти только в рекламных постах ({tp['promo']} из {tp['found']})", True))
    if web and (web.get("checked") or tp.get("found")) and not web.get("positive_reports") and web.get("verdict") != "negative":
        pts += 6
        why.append(("независимых подтверждений выплат не нашли", True))
    # вес жалоб по свежести и размеру канала, подтверждения выплат за последние 60 дней
    from . import pageintel
    signs = set(tp.get("scheme") or []) | set((page or {}).get("scheme") or [])
    for t, p_ in pageintel.scheme_points(signs):
        pts += p_
        why.append((t, True))
    if tp.get("neg30", 0) >= 5:
        pts += 15
        why.append((f"за 30 дней {tp['neg30']} свежих жалоб в Telegram", True))
    elif tp.get("neg_big", 0) >= 1:
        pts += 10
        why.append(("жалоба в крупном Telegram-канале (10 000+ подписчиков)", True))
    if tp.get("pos60", 0) >= 10:
        pts -= 8
        why.append((f"за 60 дней {tp['pos60']} подтверждений выплат в Telegram", False))
    if tg and tg.get("scam"):
        pts += 55
        why.append(("Telegram сам пометил этот аккаунт как мошеннический (SCAM)", True))
    elif tg and tg.get("fake"):
        pts += 40
        why.append(("Telegram пометил этот аккаунт как подделку (FAKE)", True))
    if tg and tg.get("verified"):
        pts -= 10
        why.append(("аккаунт подтверждён Telegram", False))
    if tg and tg.get("age_days") is not None and tg["age_days"] < 30:
        pts += 10
        why.append((f"Telegram-каналу проекта {tg['age_days']} дн.", True))
    # техпризнаки сайта (для Telegram-ботов домена нет)
    if is_web(url):
        if domain_created:
            age = (now - domain_created) // DAY
            at = age_text(age)
            if age < 30:
                pts += 25
                why.append((f"домену всего {at}: проект появился только что", True))
            elif age < 90:
                pts += 15
                why.append((f"домену {at}, он совсем молодой", True))
            elif age < 365:
                pts += 5
                why.append((f"домену {at}, меньше года", True))
            elif age >= 3 * 365:
                pts -= 5
                why.append((f"домену {at}, он давно в сети", False))
            else:
                why.append((f"возраст домена {at}", False))
        else:
            pts += 3
            why.append(("возраст домена скрыт или не удалось определить", True))
        if ssl_state == -1:
            pts += 15
            why.append(("проблема с сертификатом HTTPS", True))
        elif url.startswith("http://"):
            pts += 10
            why.append(("сайт без HTTPS", True))
    # нет сайта: возраст бота узнать нельзя, поэтому смотрим на косвенные признаки: самые ранние упоминания, возраст канала, нашу историю
    if not is_web(url):
        em = tp.get("earliest") or 0
        if em and tp.get("found", 0) < 5 and (now - em) // DAY < 180:
            why.append((f"упоминаний слишком мало ({tp.get('found', 0)}), о возрасте проекта судить нельзя", False))
        elif em:
            age = (now - em) // DAY
            if age >= 365:
                pts -= 8
                why.append((f"первые найденные упоминания больше года назад ({age_text(age)})", False))
            elif age >= 180:
                pts -= 4
                why.append(("упоминания есть больше полугода", False))
            elif age < 30:
                pts += 8
                why.append(("все упоминания свежие, старой истории нет: проект выглядит новым", True))
            else:
                pts += 3
                why.append((f"упоминаниям всего {age_text(age)}", True))
        elif web and (tp or web.get("checked")):
            pts += 6
            why.append(("не нашли ни одного упоминания с датой: у проекта нет видимой истории", True))
        if tg and (tg.get("age_days") or 0) >= 365:
            pts -= 5
            why.append((f"Telegram-каналу проекта {age_text(tg['age_days'])}", False))
        fs = (web or {}).get("first_seen")
        if fs and (now - fs) // DAY >= 30:
            pts -= 3
            why.append((f"проект в нашей базе уже {age_text((now - fs) // DAY)}", False))
    for t, bad_, p_ in pageintel.page_signals(page):  # сайт или описание Telegram-бота
        pts += p_
        why.append((t, bad_))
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
        if open_data and (domain_created or ext or page):  # ссылка не из каталога: отзывов людей нет, оцениваем по открытым данным
            why.insert(0, ("отзывов людей в каталоге нет, оценка только по открытым данным", False))
        else:
            level = "unknown"
            why.insert(0, ("пока мало отзывов, оценка предварительная", False))
    reasons = [{"t": t, "bad": b} for t, b in sorted(why, key=lambda x: not x[1])][:7]
    for r in reasons:  # «данных нет» не плюс проекту: показываем без галочки
        if not r["bad"] and r["t"].startswith(("отзывов людей в каталоге нет", "пока мало отзывов", "упоминаний слишком мало")):
            r["info"] = True
    return {"score": score, "level": level, "reasons": reasons}


# ───────────── сбор данных о домене ─────────────
_BOOT: dict = {}
_DATE_RE = re.compile(r"(?im)^\s*(?:creation date|created|created on|registered|registered on|domain registration date|registration time|"
                      r"created date|domain_dateregistration|first registered)\s*[:.]*\s*(\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4}|\d{4}\.\d{2}\.\d{2})")


def _parse_date(v: str) -> int:
    from datetime import datetime, timezone
    v = v.strip()
    for f in ("%Y-%m-%d", "%d.%m.%Y", "%Y.%m.%d"):
        try:
            ts = int(datetime.strptime(v[:10], f).replace(tzinfo=timezone.utc).timestamp())
            return ts if 631152000 < ts <= time.time() + 86400 else 0  # после 1990 и не из будущего
        except ValueError:
            continue
    return 0


def _rdap_created(data: dict) -> int:
    from datetime import datetime
    for ev in data.get("events", []):
        if ev.get("eventAction") in ("registration", "created"):
            try:
                return int(datetime.fromisoformat(ev["eventDate"].replace("Z", "+00:00")).timestamp())
            except (KeyError, ValueError):
                pass
    return 0


async def _whois43(domain: str) -> int:
    """Запасной путь: классический whois по порту 43 (сначала у IANA узнаём нужный сервер)."""
    async def ask(server: str, q: str) -> str:
        r, w = await asyncio.wait_for(asyncio.open_connection(server, 43), 10)
        w.write((q + "\r\n").encode())
        await w.drain()
        data = await asyncio.wait_for(r.read(60000), 15)
        w.close()
        return data.decode("utf-8", "ignore")
    try:
        ref = re.search(r"(?im)^refer:\s*(\S+)", await ask("whois.iana.org", domain))
        text = await ask(ref.group(1) if ref else "whois.iana.org", domain)
        m = _DATE_RE.search(text)
        return _parse_date(m.group(1)) if m else 0
    except Exception:
        return 0


async def whois_created(client: httpx.AsyncClient, domain: str) -> int:
    """Дата регистрации домена. Пробуем по очереди: rdap.org, RDAP реестра по списку IANA, whois :43. 0 — не узнали."""
    try:
        r = await client.get(f"https://rdap.org/domain/{domain}", follow_redirects=True, timeout=20)
        if r.status_code == 200:
            ts = _rdap_created(r.json())
            if ts:
                return ts
    except Exception:
        log.debug("rdap.org failed for %s", domain)
    try:
        if not _BOOT:
            b = await client.get("https://data.iana.org/rdap/dns.json", timeout=20)
            for rule in b.json().get("services", []):
                for tld in rule[0]:
                    _BOOT[tld] = rule[1][0]
        base = _BOOT.get(domain.rsplit(".", 1)[-1])
        if base:
            r = await client.get(f"{base.rstrip('/')}/domain/{domain}", follow_redirects=True, timeout=20)
            if r.status_code == 200:
                ts = _rdap_created(r.json())
                if ts:
                    return ts
    except Exception:
        log.debug("rdap bootstrap failed for %s", domain)
    return await _whois43(domain)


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
    from . import blocklist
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
    bl = await blocklist.check(p["url"])
    await db.run("UPDATE projects SET domain_created=?, ssl_state=?, intel_ts=?, bl_info=? WHERE id=?",
                 (created, st, now, json.dumps(bl, ensure_ascii=False), pid))


async def refresh_intel(limit: int = 60) -> int:
    """Раз в сутки обновляет возраст домена и SSL у проектов, у которых данные старше 7 дней."""
    now = int(time.time())
    rows = await db.q("SELECT id FROM projects WHERE status='approved' AND category NOT IN ('author','community') AND intel_ts<? ORDER BY intel_ts LIMIT ?",
                      (now - 7 * DAY, limit))
    async with httpx.AsyncClient() as client:
        for p in rows:
            await intel_project(p["id"], client)
            await asyncio.sleep(1)
    return len(rows)
