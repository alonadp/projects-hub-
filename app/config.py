import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}
DB_PATH = os.getenv("DB_PATH", "data/app.db")
DEV_MODE = os.getenv("DEV_MODE", "0") == "1"  # только для локальных тестов без Telegram

MONITOR_INTERVAL_MIN = int(os.getenv("MONITOR_INTERVAL_MIN", "10"))
FAILS_TO_DOWN = int(os.getenv("FAILS_TO_DOWN", "3"))  # сколько проверок подряд должно упасть
MAX_SUBMITS_PER_DAY = int(os.getenv("MAX_SUBMITS_PER_DAY", "3"))

CATEGORIES = [
    ("sms", "СМС и звонки", "📱"),
    ("traffic", "Трафик", "🚦"),
    ("mining", "Майнинг", "⛏"),
    ("airdrop", "Дропы и эйрдропы", "🪂"),
    ("tgapps", "Telegram Mini App", "🎮"),
    ("bots", "Боты", "🤖"),
    ("tasks", "Задания и опросы", "✅"),
    ("games", "Игры", "🕹"),
    ("other", "Другое", "✨"),
]
CATEGORY_KEYS = {c[0] for c in CATEGORIES}
