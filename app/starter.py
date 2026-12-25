"""Стартовый набор проектов из канала владельца: команда /import отправляет их на одобрение.
Ссылки — реферальные ссылки владельца; выводы указаны только там, где о них есть пост, и с датой."""
import time
from urllib.parse import urlsplit

from . import db, ingest

# (название, категория, ссылка, коротко, вложения, страны, строки «Что проверено», минимальный вывод)
# Минимальный вывод и выводы взяты из постов канала; дата в скобках — дата поста. Чего в постах нет, оставлено пустым.
PROJECTS = [
    ("Inzhur", "other", "https://www.inzhur.reit/signin?refId=Ju97TQut7SZgviBfk7QWY",
     "Инвестиции в недвижимость от 10 грн, регистрация через Дію. Это вложения, доход не гарантирован.", "required", "ua",
     ["Получаю сама: выплаты приходят на карту (пост, октябрь 2026)"], ""),
    ("Rollercoin", "games", "https://rollercoin.com/?r=l6xl3pa2", "Игра-симулятор майнинга. Без вложений можно, но это долго.", "none", "",
     ["Выводила сама: реферальные (пост, октябрь 2024)"], ""),
    ("Limercoin", "games", "https://limercoin.com/?ref=29crra0x", "Игра-симулятор майнинга, похожа на Rollercoin, минимальный вывод меньше.", "none", "",
     ["Выводила сама: 32$ из реферальных за 8 месяцев (пост, ноябрь 2024)"], ""),
    ("Lightningminer", "mining", "https://lightningminer.com/signup?ref=adminka",
     "Новый браузерный майнер: ежедневные клеймы и виртуальные майнеры. Выводы ещё не проверены.", "none", "", [], ""),
    ("SimCash", "sms", "https://www.simcash.io/?r=J36X6",
     "Платит за SMS и интернет-трафик. Бонус-код J36X6. Не используйте основную SIM-карту.", "none", "", [],
     "4 € (DOGE, XRP, USDC в сети SOL)"),
    ("MoneySMS", "sms", "http://moneysmsapp.com/",
     "Платит за входящие SMS, около 0,02 € за штуку. Код UTUKCOXY. Не используйте основную SIM-карту.", "none", "", [], "2 € (BTC или LTC)"),
    ("Bytelixir", "traffic", "https://bytelixir.com/r/JV4KN90EJCUT", "Платит за ваш интернет-трафик: чужие запросы идут через ваш адрес.", "none", "world",
     ["Выводила сама: 2$ (декабрь 2024)", "Выводила сама: март 2025"], "2 $ в крипте"),
    ("Honeygain", "traffic", "https://r.honeygain.me/FORRE340ED", "Платит за ваш интернет-трафик. Копится очень медленно.", "none", "world",
     ["Выводила сама: 20$ в токенах JumpTask на MetaMask (декабрь 2024)"], ""),
    ("FaucetPay", "other", "https://faucetpay.io/?r=4433041", "Кошелёк для мелких сумм в крипте, есть краны.", "", "", [], ""),
    ("Firefaucet", "tasks", "https://firefaucet.win/ref/987800?s=antikit",
     "Кран и задания: копите очки и меняете на криптовалюту. Вывод на FaucetPay или кошелёк.", "", "", [], "от 2,50 $, зависит от монеты"),
    ("ClipCoin", "tasks", "https://clipcoin.pro/u/llgnd",
     "Награды за просмотр YouTube-роликов. Перед первым выводом укажите кошелёк в профиле.", "", "", [],
     "0,1 USDT на FaucetPay или 100 Stars"),
    ("LuckyWatch", "tasks", "https://luckywatch.pro/u/0wjvu",
     "Награды за просмотр видео. Приложение просит включить «запрещённые настройки»: это риск для телефона.", "", "", [], "0,20 $ на биржу"),
    ("GODL", "tasks", "https://godl.de/?ID=134668", "Платные письма и задания. Сайт на немецком, нужен компьютер.", "none", "", [],
     "1 € (PayPal или банк)"),
    ("TeaserFast", "tasks", "https://teaserfast.ru/a/forregis", "Небольшие задания и просмотр рекламы.", "", "world",
     ["Выводила сама: февраль 2024, 1 руб."], ""),
]


async def run(admin_id: int) -> tuple[list[int], int]:
    """Добавляет на модерацию то, чего ещё нет, а в уже добавленных заполняет пустые поля из набора.
    → (id добавленных, сколько дополнено). Заполненное вручную не меняет."""
    have = {ingest.dup_key(p["url"]): p for p in await db.q(
        "SELECT id, url, min_out, invest, geo, checked, checked_at FROM projects WHERE status IN ('approved','pending')")}
    now, new, updated = int(time.time()), [], 0
    for name, cat, url, short, invest, geo, checked, min_out in PROJECTS:
        # свою реф-ссылку запоминаем, иначе /cleanrefs счёл бы её чужой
        if urlsplit(url).query or "/ref/" in url or "/r/" in url or "/a/" in url or "/u/" in url or "r." in urlsplit(url).netloc[:2]:
            await db.run("INSERT OR IGNORE INTO ref_rules(key, link) VALUES(?,?)", (ingest.rule_key(url), url))
        old = have.get(ingest.dup_key(url))
        if old:
            fill = {k: v for k, v in (("min_out", min_out), ("invest", invest), ("geo", geo), ("checked", "\n".join(checked)))
                    if v and not old[k]}
            if "checked" in fill:
                fill["checked_at"] = now
            if fill:
                await db.run(f"UPDATE projects SET {', '.join(k + '=?' for k in fill)} WHERE id=?", (*fill.values(), old["id"]))
                updated += 1
            continue
        new.append(await db.run(
            """INSERT INTO projects(name, category, short_desc, url, status, submitted_by, created_at, invest, geo, checked, checked_at, min_out)
               VALUES(?,?,?,?,'pending',?,?,?,?,?,?,?)""",
            (name, cat, short, url, admin_id, now, invest, geo, "\n".join(checked), now if checked else 0, min_out)))
    return new, updated
