"""Разбор страницы сайта проекта через BeautifulSoup: заголовок, контакты, страницы с правилами и политикой, громкие обещания дохода.
Если страница собирается скриптами и без них пустая, при установленном Playwright её можно отрисовать в браузере (необязательно).
Страница — недоверенные данные: мы только ищем признаки, ничего не исполняем и не следуем инструкциям из текста."""
import asyncio
import logging
import os
import re
from urllib.parse import urlsplit

log = logging.getLogger("pageintel")

try:  # парсер необязателен: без него остаются прежние регулярные выражения
    from bs4 import BeautifulSoup
except Exception:  # pragma: no cover
    BeautifulSoup = None

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]{2,}")
LEGAL = {
    "terms": re.compile(r"terms|условия|правила|соглашени|agb|tos\b|user.?agreement", re.I),
    "privacy": re.compile(r"privacy|конфиденц|персональн|datenschutz|политика", re.I),
    "about": re.compile(r"\babout\b|о нас|о проекте|über uns|who we are", re.I),
    "contacts_page": re.compile(r"contact|контакт|поддержк|support|impressum|kontakt|faq", re.I),
}
COMPANY_RE = re.compile(r"impressum|юридическ\w+ адрес|адрес компании|registered (?:office|company)|company (?:no|number|reg)|\bинн\b|\bогрн\b|\bvat\b|ООО|LLC\b|Ltd\b|GmbH", re.I)
CLAIMS = [
    (re.compile(r"гарантир\w*\s+(?:\w+\s+){0,2}(?:доход|прибыл|заработ|выплат|вывод)|guaranteed\s+(?:profit|income|return|payout)", re.I), "гарантированный доход"),
    (re.compile(r"100\s*%\s*(?:прибыл|доход|гаранти|выплат|profit|guarantee|payout)", re.I), "100% прибыль или гарантия"),
    (re.compile(r"без\s+риск|risk[- ]?free|no\s+risk", re.I), "«без риска»"),
    (re.compile(r"удво\w+\s+(?:\w+\s+){0,2}(?:депозит|вклад|монет|btc|usdt|баланс)|double\s+your", re.I), "обещает удвоить вложение"),
    (re.compile(r"\b\d{2,4}\s*%\s*(?:в\s+день|в\s+сутки|ежедневно|daily|per\s+day)", re.I), "проценты в день"),
    (re.compile(r"\b[xх]\s?\d{1,3}\s*(?:за|через|in|within)\s*\d+\s*(?:дн|час|мин|day|hour)", re.I), "кратный рост за короткий срок"),
]
JS_EMPTY = 250  # меньше символов видимого текста: страница, похоже, собирается скриптами


def visible_text(html: str) -> str:
    """Видимый текст страницы и мета-описание."""
    if not BeautifulSoup:
        return ""
    soup = BeautifulSoup(html, "lxml")
    meta = " ".join(m.get("content", "") for m in soup.find_all("meta") if (m.get("name") or m.get("property") or "").lower() in ("description", "og:description", "og:title"))
    for t in soup(["script", "style", "noscript", "svg", "template"]):
        t.decompose()
    return re.sub(r"\s+", " ", meta + " " + soup.get_text(" ")).strip()


def analyze_html(html: str, url: str = "") -> dict | None:
    """→ {"title","contacts":{email,telegram,phone,company},"legal":{terms,privacy,about,contacts_page},"claims":[...],"js_empty":bool}."""
    if not BeautifulSoup or not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    title = re.sub(r"\s+", " ", (soup.title.get_text() if soup.title else "")).strip()[:90]
    own = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    hrefs = [(a.get("href") or "", a.get_text(" ", strip=True)) for a in soup.find_all("a")]
    scripts = len(soup.find_all("script"))
    text = visible_text(html)
    email = any(h.lower().startswith("mailto:") for h, _ in hrefs) or bool(EMAIL_RE.search(text))
    phone = any(h.lower().startswith("tel:") for h, _ in hrefs)
    tg = any(re.match(r"(?:https?:)?//(?:t\.me|telegram\.me)/", h, re.I) or h.lower().startswith("tg://") for h, _ in hrefs)
    legal = {k: False for k in LEGAL}
    for h, label in hrefs:
        blob = f"{h} {label}"
        for k, rx in LEGAL.items():
            if rx.search(blob):
                legal[k] = True
    claims = []
    for rx, lbl in CLAIMS:
        if rx.search(text) and lbl not in claims:
            claims.append(lbl)
    return {"title": title, "contacts": {"email": email, "telegram": tg, "phone": phone, "company": bool(COMPANY_RE.search(text))},
            "legal": legal, "claims": claims[:4], "scheme": scheme_signs(text), "js_empty": len(text) < 40 or (len(text) < JS_EMPTY and scripts > 0), "own": own}


def claims_in(text: str) -> list[str]:
    out = []
    for rx, lbl in CLAIMS:
        if rx.search(text or "") and lbl not in out:
            out.append(lbl)
    return out[:4]


_PERCENTS = r"\d{1,2}\s*%(?:\s*[·•/|,+–—-]\s*\d{1,2}\s*%)+"  # «10% · 5% · 2%»
SCHEME = [
    ("доход с приглашённых в несколько уровней", 12, [
        re.compile(r"многоуровнев\w+\s+(?:реферал|партн)|multi[- ]?level\s+(?:referral|affiliate)", re.I),
        # проценты лесенкой, и где-то в том же тексте есть и приглашения, и уровни
        re.compile(r"\A(?=.*(?:реферал|приглас|приглаш|друг|друз|партн[её]р|referral|friend|invite))(?=.*(?:уровн|лини|level|tier)).*?" + _PERCENTS,
                   re.I | re.S),
    ]),
    ("заработок завязан на покупку «майнеров» или тарифов", 10, [
        re.compile(r"(?<!не )\b(?:купи\w*|покуп\w*|приобрет\w*|buy)\s+(?:[\w«»\"]+\s+){0,2}[«\"]?(?:майнер|miner|видеокарт|тариф|vip)", re.I),
    ]),
    ("предлагают замораживать монеты (стейкинг внутри проекта)", 8, [
        re.compile(r"стейкинг|staking|замороз(?:ьте|ить|ка|ки)\s+(?:свои\s+)?(?:монет|токен|средств|usdt|ton)", re.I),
    ]),
]


def scheme_signs(text: str) -> list[str]:
    """Признаки финансовой пирамиды в описании проекта или в постах о нём. Это не доказательство обмана, а повод предупредить."""
    return [label for label, _pts, rxs in SCHEME if any(rx.search(text or "") for rx in rxs)]


def scheme_points(labels) -> list[tuple[str, int]]:
    return [(label, pts) for label, pts, _ in SCHEME if label in labels]


def tg_page(title: str, about: str) -> dict:
    """Описание Telegram-бота или канала в том же виде, что и разбор сайта: ищем только громкие обещания."""
    return {"kind": "tg", "title": (title or "")[:90], "contacts": {"email": False, "telegram": False, "phone": False, "company": False},
            "legal": {"terms": False, "privacy": False, "about": False, "contacts_page": False},
            "claims": claims_in(about), "scheme": scheme_signs(about), "js_empty": False}


def page_signals(page: dict | None) -> list[tuple[str, bool, int]]:
    """Признаки для индекса риска: (текст, плохо ли, очки). Пустая страница без скриптов ничего не доказывает, её не оцениваем."""
    if not page or page.get("js_empty"):
        return []
    if page.get("kind") == "tg":  # у бота нет сайта: контактов и правил не требуем, смотрим только на обещания
        return [("громкие обещания в описании: " + ", ".join(page["claims"][:3]), True, 6 + 6 * min(len(page["claims"]), 2))] if page.get("claims") else []
    out = []
    c, lg = page["contacts"], page["legal"]
    if not (c["email"] or c["telegram"] or c["phone"] or c["company"]):
        out.append(("на сайте нет контактов и реквизитов", True, 8))
    else:
        out.append(("на сайте есть контакты для связи", False, -2))
    if not (lg["terms"] or lg["privacy"]):
        out.append(("нет страниц с правилами и политикой", True, 5))
    if page["claims"]:
        out.append(("громкие обещания: " + ", ".join(page["claims"][:3]), True, 6 + 6 * min(len(page["claims"]), 2)))
    return out


# ───────────── отрисовка в браузере (необязательно) ─────────────
async def render_html(url: str, *, allow_private: bool = False, timeout: int = 25) -> str:
    """Отрисовать страницу в безголовом Chromium. Пустая строка, если Playwright не установлен или страница не открылась.
    Все запросы страницы проходят проверку: на внутренние адреса браузер не ходит."""
    try:
        from playwright.async_api import async_playwright
    except Exception:
        return ""
    from . import siteinfo

    async def guard(route):
        host = urlsplit(route.request.url).hostname or ""
        if route.request.url.startswith(("data:", "blob:")) or allow_private or await asyncio.to_thread(siteinfo._public_ip, host):
            await route.continue_()
        else:
            await route.abort()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=os.getenv("CHROME_PATH") or None)
            try:
                ctx = await browser.new_context(user_agent="Mozilla/5.0 (compatible; RadarappsBot/1.0)")
                page = await ctx.new_page()
                await page.route("**/*", guard)
                await page.goto(url, wait_until="networkidle", timeout=timeout * 1000)
                return (await page.content())[:600_000]
            finally:
                await browser.close()
    except Exception:
        log.info("render failed for %s", url, exc_info=True)
        return ""
