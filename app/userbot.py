"""Чтение каналов-источников через твой Telegram-аккаунт (Telethon). Включается, когда заданы
TG_API_ID, TG_API_HASH, SOURCE_CHANNELS и сделан вход: python -m scripts.tg_login"""
import asyncio
import logging
import os

from . import config, ingest, tgindex
from .bot import notify_admins_ingested

log = logging.getLogger("userbot")
CLIENT = None  # подключённый Telethon-клиент, им пользуется webintel для статистики каналов


async def run_userbot() -> None:
    global CLIENT
    if not (config.TG_API_ID and config.TG_API_HASH):  # каналы-источники необязательны: вход нужен и для поиска по Telegram
        return
    from telethon import TelegramClient, events

    while True:
        try:
            client = TelegramClient(config.SESSION_PATH, config.TG_API_ID, config.TG_API_HASH)
            await client.connect()
            if not await client.is_user_authorized():
                log.warning("Telethon: нет входа. Выполни на сервере: python -m scripts.tg_login")
                await client.disconnect()
                return
            CLIENT = client
            try:
                os.chmod(config.SESSION_PATH + ".session", 0o600)
            except OSError:
                pass

            async def handler(event):
                try:
                    msg = event.message
                    urls = []
                    for ent, txt in msg.get_entities_text():
                        name = type(ent).__name__
                        if name == "MessageEntityTextUrl":
                            urls.append(ent.url)
                        elif name == "MessageEntityUrl":
                            urls.append(txt)
                    chat = await event.get_chat()
                    src = f"@{chat.username}" if getattr(chat, "username", None) else getattr(chat, "title", "канал")
                    res = await ingest.ingest(msg.message or "", urls, src)
                    await notify_admins_ingested(res)
                except Exception:
                    log.exception("userbot handler")

            await tgindex.load_watched()
            client.add_event_handler(tgindex.on_new_message, events.NewMessage(incoming=True))
            if config.SOURCE_CHANNELS:
                client.add_event_handler(handler, events.NewMessage(chats=config.SOURCE_CHANNELS))
                log.info("Telethon: слушаю каналы %s", ", ".join(config.SOURCE_CHANNELS))
            else:
                log.info("Telethon: вход есть, каналов-источников нет (работает только поиск по Telegram и статистика каналов)")
            await client.run_until_disconnected()
        except asyncio.CancelledError:
            raise
        except Exception:
            CLIENT = None
            log.exception("userbot crashed, restart in 60s")
            await asyncio.sleep(60)
