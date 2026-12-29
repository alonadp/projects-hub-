"""Стартовый набор проектов из канала владельца: команда /import отправляет их на одобрение.
Ссылки — реферальные ссылки владельца; выводы указаны только там, где о них есть пост, и с датой."""
import time
from urllib.parse import urlsplit

from . import db, ingest

# (название, категория, ссылка, коротко, вложения, страны, строки «Что проверено»)
PROJECTS = [
    ("Inzhur", "other", "https://www.inzhur.reit/signin?refId=Ju97TQut7SZgviBfk7QWY", "Инвестиционные сертификаты на недвижимость. Это вложения, а не заработок без денег.", "required", "ua", []),
    ("Rollercoin", "games", "https://rollercoin.com/?r=l6xl3pa2", "Игра-симулятор майнинга.", "", "", []),
    ("Limercoin", "games", "https://limercoin.com/?ref=29crra0x", "Игра-симулятор майнинга, похожа на Rollercoin.", "", "", []),
    ("Lightningminer", "mining", "https://lightningminer.com/signup?ref=adminka", "Браузерный майнер: ежедневные клеймы и виртуальные майнеры.", "", "", []),
    ("SimCash", "sms", "https://www.simcash.io/?r=J36X6", "Платит за входящие SMS. Бонус-код J36X6. Лучше не использовать основную SIM-карту.", "none", "", []),
    ("MoneySMS", "sms", "http://moneysmsapp.com/", "Платит за входящие SMS. Код при регистрации UTUKCOXY. Не используйте основную SIM-карту.", "none", "", []),
    ("Bytelixir", "traffic", "https://bytelixir.com/r/JV4KN90EJCUT", "Платит за ваш интернет-трафик: чужие запросы идут через ваш адрес.", "none", "world",
     ["Выводила сама: декабрь 2024", "Выводила сама: март 2025"]),
    ("Honeygain", "traffic", "https://r.honeygain.me/FORRE340ED", "Платит за ваш интернет-трафик: чужие запросы идут через ваш адрес.", "none", "world",
     ["Выводила сама: декабрь 2024, 20$ в токенах JumpTask"]),
    ("FaucetPay", "other", "https://faucetpay.io/?r=4433041", "Кошелёк для мелких сумм в крипте, есть краны.", "", "", []),
    ("Firefaucet", "tasks", "https://firefaucet.win/ref/987800?s=antikit", "Кран и задания: копите очки и меняете на криптовалюту.", "", "", []),
    ("ClipCoin", "tasks", "https://clipcoin.pro/u/llgnd", "Небольшие награды за просмотр видео.", "", "", []),
    ("LuckyWatch", "tasks", "https://luckywatch.pro/u/0wjvu", "Награды за просмотр видео на YouTube.", "", "", []),
    ("GODL", "tasks", "https://godl.de/?ID=134668", "Платные письма и небольшие задания.", "", "", []),
    ("TeaserFast", "tasks", "https://teaserfast.ru/a/forregis", "Небольшие задания и просмотр рекламы.", "", "world", ["Выводила сама: февраль 2024, 1 руб."]),
]


async def run(admin_id: int) -> list[int]:
    """Добавляет на модерацию то, чего ещё нет. → id добавленных."""
    have = {ingest.dup_key(p["url"]) for p in await db.q("SELECT url FROM projects WHERE status IN ('approved','pending','archived')")}
    now, new = int(time.time()), []
    for name, cat, url, short, invest, geo, checked in PROJECTS:
        # свою реф-ссылку запоминаем, иначе /cleanrefs счёл бы её чужой
        if urlsplit(url).query or "/ref/" in url or "/r/" in url or "/a/" in url or "/u/" in url or "r." in urlsplit(url).netloc[:2]:
            await db.run("INSERT OR IGNORE INTO ref_rules(key, link) VALUES(?,?)", (ingest.rule_key(url), url))
        if ingest.dup_key(url) in have:
            continue
        new.append(await db.run(
            """INSERT INTO projects(name, category, short_desc, url, status, submitted_by, created_at, invest, geo, checked, checked_at)
               VALUES(?,?,?,?,'pending',?,?,?,?,?,?)""",
            (name, cat, short, url, admin_id, now, invest, geo, "\n".join(checked), now if checked else 0)))
    return new
