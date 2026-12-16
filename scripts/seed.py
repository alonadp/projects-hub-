"""Демо-данные для локальной проверки: python -m scripts.seed"""
import asyncio
import time

from app import db

DEMO = [
    ("Rollercoin", "mining", "Браузерный майнинг BTC без вложений, вывод от небольшого порога", "https://rollercoin.com"),
    ("Inzhur", "tasks", "Просто пройти регистрацию и задания — получить бонус", "https://example.com"),
    ("Тапалка Gems", "tgapps", "Тап-игра в Telegram с airdrop и квестами", "https://example.org"),
    ("SMS Receiver", "sms", "Приём СМС и звонков на свой номер за вознаграждение", "https://example.net"),
    ("TrafficBox", "traffic", "Делишься каналом/трафиком — получаешь процент", "https://www.iana.org"),
    ("Dead Project", "other", "Проект, который давно не отвечает (для теста мониторинга)", "https://this-domain-does-not-exist-12345.com"),
]


async def main():
    await db.init()
    now = int(time.time())
    for i, (name, cat, desc, url) in enumerate(DEMO):
        if await db.q1("SELECT id FROM projects WHERE url=?", (url,)):
            continue
        await db.run(
            """INSERT INTO projects(name, category, short_desc, description, url, status, created_at)
               VALUES(?,?,?,?,?, 'approved', ?)""",
            (name, cat, desc, desc + ".\n\nДемо-описание: здесь будут шаги, условия и порог вывода.", url, now - i * 3600),
        )
    await db.close()
    print("ok")


asyncio.run(main())
