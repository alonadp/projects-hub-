"""Один раз: вход в Telegram-аккаунт для чтения каналов-источников.
Запуск на сервере:  cd ~/projects-hub && .venv/bin/python -m scripts.tg_login"""
import os

from telethon.sync import TelegramClient

from app import config

if not (config.TG_API_ID and config.TG_API_HASH):
    raise SystemExit("Сначала впиши TG_API_ID и TG_API_HASH в .env (берутся на my.telegram.org)")
os.makedirs(os.path.dirname(config.SESSION_PATH) or ".", exist_ok=True)
with TelegramClient(config.SESSION_PATH, config.TG_API_ID, config.TG_API_HASH) as client:
    me = client.get_me()
    os.chmod(config.SESSION_PATH + ".session", 0o600)
    print(f"Готово: вошла как {me.first_name} (@{me.username}). Теперь перезапусти сервис.")
