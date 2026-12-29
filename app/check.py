"""SCAM CHECK по любой ссылке: человек вставляет адрес сайта или бота, бот собирает открытые данные и даёт заключение.
Используются те же проверки, что и для проектов каталога: возраст домена, HTTPS, текст сайта, отзывы в сети, Telegram-канал."""
import asyncio
import json
import logging
import time
from urllib.parse import urlsplit

import httpx

from . import blocklist, config, db, identity, pageintel, risk, services, siteinfo, terms, webintel

log = logging.getLogger("check")
CACHE_H = 12
# у каждого шага свой предел (сек): медленный шаг пропускаем и отдаём то, что успели, а не теряем всю проверку
T_SITE, T_AI, T_WEB, T_TG_POSTS, T_TG_STATS = 25, 15, 55, 35, 10
T_TOTAL = 120
_quota_lock = asyncio.Lock()  # проверка лимита и запись попытки — одним шагом

STATUS = {
    "confirmed": "Есть независимые подтверждения",
    "warning": "Обнаружены тревожные признаки",
    "serious": "Есть серьёзные сигналы риска",
    "unknown": "Пока невозможно сделать вывод",
}


class CheckError(Exception):
    def __init__(self, msg: str, code: int = 400):
        super().__init__(msg)
        self.code = code


def parse_target(raw: str) -> tuple[str, str, str]:
    """→ (ссылка, ключ для кэша, имя для поиска). CheckError, если это не похоже на адрес."""
    raw = (raw or "").strip().split()[0] if (raw or "").strip() else ""
    url = services.normalize_url(raw)
    p = urlsplit(url)
    host = (p.hostname or "").lower().removeprefix("www.")
    if not host or "." not in host or len(url) > 300 or p.scheme not in ("http", "https"):
        raise CheckError("Не похоже на ссылку. Пришли адрес сайта или бота, например example.com или t.me/name_bot")
    if host in ("t.me", "telegram.me"):
        seg = p.path.strip("/").split("/")[0]
        if not seg or seg.startswith("+") or seg.lower() in ("joinchat", "addstickers", "share", "s"):
            raise CheckError("Для Telegram пришли ссылку на бота или канал вида t.me/название")
        target = identity.telegram_target(url)
        if not target:
            raise CheckError("Некорректное имя Telegram")
        return "https://" + target, target, target.removeprefix("t.me/")
    key = risk.registrable(host)
    return f"{p.scheme}://{p.netloc}{p.path or ''}".rstrip("/"), key, key.split(".")[0]


async def _within(seconds: float, aw, default=None):
    try:
        return await asyncio.wait_for(aw, seconds)
    except asyncio.TimeoutError:
        log.warning("check: шаг не уложился в %s с", seconds)
        return default


def status_of(level: str, web: dict | None, score: int, bl: dict | None = None) -> str:
    v = (web or {}).get("verdict")
    if level == "high" or v == "negative" or (bl and bl.get("hit")):
        return "serious"
    if level == "mid":
        return "warning"
    if level == "low" and v == "positive" and (web or {}).get("positive_reports", 0) >= 2 and webintel.confirming_sources(web) >= 2:
        return "confirmed"
    return "unknown"


async def _quota(user_id: int, is_admin: bool, pro: bool) -> None:
    if is_admin:
        return
    limit = config.SCAN_PER_DAY_PRO if pro else config.SCAN_PER_DAY
    used = (await db.q1("SELECT COUNT(*) n FROM check_log WHERE user_id=? AND ts>?", (user_id, int(time.time()) - 86400)))["n"]
    if used >= limit:
        raise CheckError(f"Лимит проверок на сегодня исчерпан ({limit})." + ("" if pro else " С PRO их больше."), 429)


async def _collect(url: str, key: str, name: str) -> dict:
    is_tg = key.startswith("t.me/")
    host = urlsplit(url).hostname or ""
    now = int(time.time())
    created = 0
    ssl_state = 0
    text = ""
    page = None
    bl = None
    if not is_tg:
        import socket
        try:
            await asyncio.to_thread(socket.getaddrinfo, host, 443)
        except socket.gaierror:
            raise CheckError("Такого сайта не нашла: домен не существует или не открывается. Проверь, нет ли опечатки в адресе.")
        if not await asyncio.to_thread(siteinfo._public_ip, host):
            raise CheckError("Эту ссылку проверить нельзя: адрес не публичный.")

        async def dom():
            async with httpx.AsyncClient() as c:
                return await risk.whois_created(c, risk.registrable(host))
        created, ssl_state, pg, bl = await asyncio.gather(
            _within(T_SITE, dom()), _within(T_SITE, risk.ssl_check(host) if url.startswith("https") else asyncio.sleep(0, 0)),
            _within(T_SITE, siteinfo.fetch_page(url, 7000)), _within(T_SITE, blocklist.check(url)), return_exceptions=True)
        created = created if isinstance(created, int) else 0
        ssl_state = ssl_state if isinstance(ssl_state, int) else 0
        text, page = pg if isinstance(pg, tuple) else ("", None)
        bl = bl if isinstance(bl, dict) else None
    use_ai = bool(config.ANTHROPIC_API_KEY) and not config.WEB_FREE
    tg_task = asyncio.ensure_future(webintel.tg_stats(webintel.tg_username(url, ""))) if is_tg else None
    site = None
    tg_pre = None
    if is_tg:
        tg_pre = await _within(T_TG_STATS, tg_task)
        if isinstance(tg_pre, dict) and tg_pre.get("about"):
            text = tg_pre["about"]
            page = pageintel.tg_page(tg_pre.get("title", ""), text)
    if text:
        try:
            raw = (await _within(T_AI, siteinfo.ai_extract(text)) if use_ai else None) or siteinfo.heuristic_extract(text)
            site = siteinfo.clean({**raw, "page": page} if page else raw)
        except Exception:
            log.exception("site extract")
    web_fn = webintel.smart_report
    subject = webintel._host(url) if is_tg else risk.registrable(host)
    slow = {"verdict": "no_data", "summary": "Поиск отзывов не успел ответить.", "scam_reports": 0, "positive_reports": 0,
            "sources": [], "checked": 0, "found": 0, "search_failed": True, "mode": "free"}
    web, tgp = await asyncio.gather(
        _within(T_WEB, web_fn(name, url), slow),
        _within(T_TG_POSTS, webintel.tg_posts(name, subject, [(tg_pre or {}).get("title", "")] if is_tg else None)),
        return_exceptions=True)
    web = web if isinstance(web, dict) else None
    tg = tg_pre if is_tg and isinstance(tg_pre, dict) else None
    if not is_tg:
        t2 = await _within(T_TG_STATS, webintel.tg_stats(webintel.tg_username(url, "")))
        tg = t2 if isinstance(t2, dict) else None
    web = webintel.merge_tg(web, tgp if isinstance(tgp, dict) else None)
    fkey = subject
    row = await db.q1("SELECT ts FROM first_seen WHERE key=?", (fkey,))
    await db.run("INSERT OR IGNORE INTO first_seen(key, ts) VALUES(?,?)", (fkey, now))
    if web is not None:
        web = {**web, "first_seen": row["ts"] if row else now}
    ext = {"web": web, "tg": tg, "ts": now} if (web or tg) else None
    rk = risk.compute(up=0, down=0, paid=0, unpaid=0, scam=0, proofs=0, uptime=None, online=(1 if text else None), verified=False,
                      url=url, domain_created=created, ssl_state=ssl_state, ext=ext, now=now, open_data=True,
                      page=(site or {}).get("page"), bl=bl)
    st = status_of(rk["level"], web, rk["score"], bl)
    if rk["level"] == "low" and st == "unknown":
        # An absence of identified risks is not evidence of safety, for websites or Mini Apps.
        rk = {**rk, "level": "unknown"}
    return {
        "url": url, "key": key, "name": name, "risk": rk, "domain": risk.domain_info(url, created, now), "ssl_state": ssl_state,
        "ext": ext, "site": site, "terms": terms.inspect(site, web), "blocklist": bl if bl and bl.get("hit") else None,
        "status": st, "ts": now,
        "reachable": bool(text) if not is_tg else None,
    }


async def run(raw: str, user_id: int, is_admin: bool = False, pro: bool = False) -> dict:
    """Проверить ссылку. Каждый запуск ищет заново, старый результат не показывается."""
    url, key, name = parse_target(raw)
    now = int(time.time())
    if True:
        # место в лимите занимаем сразу (иначе параллельные запросы его обойдут), а при ошибке возвращаем
        async with _quota_lock:
            await _quota(user_id, is_admin, pro)
            slot = await db.run("INSERT INTO check_log(user_id, key, ts) VALUES(?,?,?)", (user_id, key, now))
        try:
            res = await asyncio.wait_for(_collect(url, key, name), T_TOTAL)
        except BaseException as ex:
            await db.run("DELETE FROM check_log WHERE rowid=?", (slot,))
            if isinstance(ex, asyncio.TimeoutError):
                raise CheckError("Проверка заняла слишком много времени. Попробуй позже, она не списана.", 504)
            raise
        if ((res.get("ext") or {}).get("web") or {}).get("search_failed"):
            # поиск не ответил: результат не запоминаем и проверку не списываем, пусть попробует позже
            await db.run("DELETE FROM check_log WHERE rowid=?", (slot,))
        else:
            await db.run("INSERT INTO link_checks(key, url, data, ts) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET url=excluded.url, data=excluded.data, ts=excluded.ts",
                         (key, url, json.dumps(res, ensure_ascii=False), now))
        res["cached"] = False
    res["status_text"] = STATUS[res["status"]]
    # если проект уже есть в каталоге, подскажем его
    for p in await db.q("SELECT id, url FROM projects WHERE status='approved' AND category NOT IN ('author','community')"):
        from . import ingest
        if ingest.url_key(p["url"]) == ingest.url_key(url) or (not key.startswith("t.me/") and risk.registrable(urlsplit(p["url"]).netloc.lower().split(":")[0]) == key):
            res["catalog_id"] = p["id"]
            break
    return res


async def run_quick(raw: str, user_id: int, is_admin: bool = False, pro: bool = False) -> dict:
    """Short first pass: community data, local phishing list, recent local mentions, bounded availability.
    Never calls an LLM or paid Telegram search, and never reports a project as safe.
    """
    from . import ingest, monitor, tgindex
    clean = services.normalize_url((raw or "").strip().split()[0]) if (raw or "").strip() else ""
    try:
        parsed = urlsplit(clean)
        if parsed.username or parsed.password or parsed.port not in (None, 80, 443):
            raise CheckError("Нужна обычная публичная ссылка без логина или нестандартного порта.")
        url, key, _ = parse_target(raw)
    except ValueError as ex:
        raise CheckError("Некорректная ссылка.") from ex
    is_tg = key.startswith("t.me/")
    host = urlsplit(url).hostname or ""
    if not is_tg:
        public = await _within(3, asyncio.to_thread(siteinfo._public_ip, host), False)
        if not public:
            raise CheckError("Не удалось подтвердить публичный адрес сайта.")
    now = int(time.time())
    async with _quota_lock:
        await _quota(user_id, is_admin, pro)
        slot = await db.run("INSERT INTO check_log(user_id,key,ts) VALUES(?,?,?)", (user_id,key,now))
    try:
        target = ingest.dup_key(clean)
        pid = next((r["id"] for r in await db.q("SELECT id,url FROM projects WHERE status='approved' AND category NOT IN ('author','community')")
                    if ingest.dup_key(r["url"]) == target), None)
        p = await services.get_project(pid, user_id) if pid else None
        needles = [key]
        if is_tg and "/" not in key.removeprefix("t.me/"):
            needles.append("@" + key.removeprefix("t.me/"))
        async def probe():
            if p:
                return p["online"], p["last_check"]
            async with httpx.AsyncClient() as client:
                ok, _, code = await monitor.probe(client, url)
            return (True if ok and code is not None and code < 400 else None), now
        hit, posts, availability = await asyncio.gather(
            _within(2, blocklist.local_hit(host), None) if not is_tg else asyncio.sleep(0, None),
            _within(3, tgindex.search(needles, limit=100), None),
            _within(6, probe(), (None, None)), return_exceptions=True)
        hit = hit if isinstance(hit, str) else None
        coverage = isinstance(posts, list)
        local = webintel.classify_posts(posts if coverage else [], needles)
        online, checked_at = availability if isinstance(availability, tuple) else (None, None)
        warnings, facts = [], []
        if hit:
            warnings.append("Домен найден в локальном списке фишинга.")
        if p:
            if p["proofs"]:
                facts.append(f"Принято скриншотов выплат от участников: {p['proofs']}.")
            if p["paid"]:
                facts.append(f"Отметили «платит»: {p['paid']}.")
            if p["unpaid"] or p["scam"]:
                warnings.append(f"Жалобы в каталоге: не платит — {p['unpaid']}, скам — {p['scam']}.")
            if p["flag"] or (p.get("risk") or {}).get("level") == "high":
                warnings.append("Ранее выявлены серьёзные сигналы риска; открой полный отчёт для подробностей.")
        if local["neg"] or local["scheme"]:
            warnings.append(f"Тревожные упоминания в локальной базе каналов: {local['neg']}; требуется проверка.")
        if online == 0:
            warnings.append("По последней проверке в каталоге проект не отвечает.")
        if online == 1:
            facts.append("Публичная страница отвечает" + (" (последний мониторинг каталога)." if p else "."))
        else:
            facts.append("Доступность сейчас не подтверждена.")
        facts.append(f"Упоминаний в своей базе: {local['found']}." if coverage else "Локальный поиск не успел ответить.")
        if not p or not p["proofs"]:
            facts.append("Подтверждённых выплат в каталоге нет или недостаточно данных.")
        return {"key":key,"url":url,"catalog_id":pid,"status":"serious" if hit or (p and p["flag"]) else "warning" if warnings else "unknown",
                "warnings":warnings,"facts":facts,"sources":[x for x in local["sources"] if x.get("tone") in ("neg","mixed","pos")][:3],
                "ts":now,"last_check":checked_at,"quick":True}
    except BaseException:
        await db.run("DELETE FROM check_log WHERE rowid=?", (slot,))
        raise


def to_text(r: dict) -> str:
    """Короткий ответ для бота (HTML)."""
    from html import escape as e
    from . import ingest
    rk = r["risk"]
    icon = {"confirmed": "🟢", "warning": "🟡", "serious": "🔴", "unknown": "⚪️"}[r["status"]]
    lines = [f"🛡 <b>Анализ проекта</b>", f"<b>{e(r['key'])}</b>", "", f"{icon} <b>{r['status_text']}</b>"]
    lines.append(f"Риск: {'?' if rk['level'] == 'unknown' else str(rk['score']) + '/100'}")
    d = r.get("domain")
    if d:
        lines.append(f"Возраст домена: <b>{e(d['age']) if d.get('age') else 'не удалось определить'}</b>")
    for x in rk["reasons"][:5]:
        lines.append(f"{'⚠️' if x['bad'] else 'ℹ️' if x.get('info') else '✅'} {e(x['t'])}")
    w = (r.get("ext") or {}).get("web")
    conditions = r.get("terms") or terms.inspect(r.get("site"), w)
    if conditions["investment"] != "unknown":
        lines.append(f"Условия входа: {e(conditions['investment_label'])}.")
    if rate := conditions.get("high_return"):
        daily = f"{rate['daily_percent']:g}".replace(".", ",")
        lines.append(f"⚠️ Обещание высокой доходности: ≈ {daily}% в сутки без капитализации. Это заявленная, не подтверждённая доходность; не доказательство скама.")
    if w and w.get("search_failed"):
        lines.append("\n⚠️ Поисковик с сервера не ответил, отзывы в сети проверить не удалось. Попробуй позже, эта проверка не списана.")
    elif w:
        lines.append(f"\n<b>В сети:</b> {e(webintel._REF_QUERY_RE.sub('', w['summary']))}" if w.get("summary") else "")
        if w.get("found") is not None:
            lines.append(f"Найдено страниц: {w['found']}, с упоминанием сайта: {w.get('checked', 0)}")
        for s in [s for s in (w.get("sources") or []) if not s.get("bare")][:3]:
            link = ingest.strip_ref(s["url"])[0] if ingest.strip_ref(s["url"])[1] else s["url"]
            mark = "📢 реклама: " if s.get("tone") == "promo" else ""  # чтобы рекламу не приняли за отзыв
            lines.append(f"• {mark}<a href=\"{e(link, quote=True)}\">{e(s['title'])}</a>")
    else:
        lines.append("\nОтзывы в сети найти не удалось, поисковик не ответил.")
    host = (urlsplit(r.get("url") or "").hostname or "").removeprefix("www.")
    if host and host not in ("t.me", "telegram.me"):
        lines.append(f'\n<b>Проверить ещё:</b> <a href="https://www.scamadviser.com/check-website/{e(host)}">ScamAdviser</a> · '
                     f'<a href="https://www.trustpilot.com/review/{e(host)}">Trustpilot</a> · <a href="https://www.virustotal.com/gui/domain/{e(host)}">VirusTotal</a>')
    if r.get("catalog_id"):
        lines.append("\nПроект есть в каталоге: там голоса и отзывы людей.")
    lines.append("\n<i>Автоматическая оценка по открытым данным, а не гарантия. Вкладывай только то, что не жалко потерять.</i>")
    return "\n".join(x for x in lines if x is not None)
