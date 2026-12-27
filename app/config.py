import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
_admin_list = [int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x]
ADMIN_IDS = set(_admin_list)
OWNER_ID = _admin_list[0] if _admin_list else 0  # чей Telegram-айди подставляется в реф-ссылки ботов
DB_PATH = os.getenv("DB_PATH", "data/app.db")
DEV_MODE = os.getenv("DEV_MODE", "0") == "1"  # только для локальных тестов без Telegram

MONITOR_INTERVAL_MIN = int(os.getenv("MONITOR_INTERVAL_MIN", "10"))
FAILS_TO_DOWN = int(os.getenv("FAILS_TO_DOWN", "3"))  # сколько проверок подряд должно упасть
MAX_SUBMITS_PER_DAY = int(os.getenv("MAX_SUBMITS_PER_DAY", "3"))

# автоимпорт проектов
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
AI_MODEL = os.getenv("AI_MODEL", "claude-haiku-5-5").strip()
TG_API_ID = int(os.getenv("TG_API_ID", "0") or 0)          # для чтения чужих каналов (my.telegram.org)
TG_API_HASH = os.getenv("TG_API_HASH", "").strip()
SOURCE_CHANNELS = [x.strip().lstrip("@").replace("https://t.me/", "") for x in os.getenv("SOURCE_CHANNELS", "").split(",") if x.strip()]
SESSION_PATH = os.getenv("SESSION_PATH", "data/userbot")

DIGEST_CHAT = os.getenv("DIGEST_CHAT", "").strip()  # канал для автопоста Топ-5, напр. @mychannel (бот — админ)
WEB_FREE = os.getenv("WEB_FREE", "0") == "1"  # 1 = искать отзывы бесплатно (DuckDuckGo), даже если есть ключ ИИ
SCAN_PER_DAY = int(os.getenv("SCAN_PER_DAY", "3"))        # проверок «на скам» в сутки на человека
SCAN_PER_DAY_PRO = int(os.getenv("SCAN_PER_DAY_PRO", "15"))
SCAN_CACHE_HOURS = int(os.getenv("SCAN_CACHE_HOURS", "6"))  # свежую проверку проекта повторно не запускаем
BOT_USERNAME = ""  # заполняется при старте бота
# цены в Telegram Stars (можно менять в .env)
PRICES = {
    "feature7": int(os.getenv("PRICE_FEATURE_7", "300")),
    "feature30": int(os.getenv("PRICE_FEATURE_30", "1000")),
    "verify": int(os.getenv("PRICE_VERIFY", "500")),
    "pro": int(os.getenv("PRICE_PRO_30", "100")),
}
PRODUCT_NAMES = {
    "feature7": "Рекомендуем: 7 дней",
    "feature30": "Рекомендуем: 30 дней",
    "verify": "Значок «Проверено командой»",
    "pro": "PRO на 30 дней",
}

CATEGORIES = [
    ("sms", "СМС и звонки", "📱"),
    ("traffic", "Трафик", "🚦"),
    ("mining", "Майнинг", "⛏"),
    ("airdrop", "Дропы и эйрдропы", "🪂"),
    ("tgapps", "Telegram Mini App", "🎮"),
    ("bots", "Боты", "🤖"),
    ("tasks", "Задания и опросы", "✅"),
    ("games", "Игры", "🕹"),
    ("banks", "Банки", "🏦"),
    ("crypto_cards", "Криптокарты", "💳"),
    ("other", "Другое", "✨"),
]
CATEGORY_KEYS = {c[0] for c in CATEGORIES}

# чёрные списки фишинга (список доменов с GitHub бесплатный; ключи Google Safe Browsing и abuse.ch необязательны)
BLOCKLIST_URL = os.getenv("BLOCKLIST_URL", "https://raw.githubusercontent.com/Phishing-Database/Phishing.Database/master/phishing-domains-ACTIVE.txt")
GSB_KEY = os.getenv("GSB_KEY", "")
URLHAUS_KEY = os.getenv("URLHAUS_KEY", "")

# своя база постов из каналов для поиска упоминаний
WATCH_AUTO = os.getenv("WATCH_AUTO", "1") == "1"            # сам находить каналы про заработок (вступать не нужно)
WATCH_MAX = int(os.getenv("WATCH_MAX", "400"))              # сколько каналов держим в базе
WATCH_PER_RUN = int(os.getenv("WATCH_PER_RUN", "3"))        # сколько новых каналов за один заход (за заход (раз в 3 часа))
WATCH_KEYWORDS = [x.strip() for x in os.getenv("WATCH_KEYWORDS", "антискам,скам боты,проверка ботов,отзывы боты заработок,кидалы телеграм,разоблачение мошенников,заработок бот,заработок в телеграм,заработок без вложений,тапалки,мини-приложения заработок,airdrop,аирдроп ton,крипто заработок,ton заработок,майнинг бот,смс заработок,p2e игры,выплаты бот,обзор ботов заработок").split(",") if x.strip()]
DEALS_ENABLED = os.getenv("DEALS_ENABLED", "0") == "1"  # временно скрыта из меню и фонового поиска
DEALS_ASK_PER_DAY = int(os.getenv("DEALS_ASK_PER_DAY", "5"))  # сколько новых списков в сутки может запросить человек (админ без лимита)
DEALS_PER_RUN = int(os.getenv("DEALS_PER_RUN", "30"))       # сколько постов за заход разбирает нейросеть для раздела «Халява»
TG_SEARCH_STARS = int(os.getenv("TG_SEARCH_STARS", "0"))   # макс. Stars за один платный запрос поиска по всем постам Telegram; 0 = только бесплатные

# ИИ-агент: сам придумывает запросы, ищет в сети и Telegram, открывает страницы и делает вывод (как Grok)
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "deepseek/deepseek-chat").strip()
AGENT = os.getenv("AGENT", "1") == "1"                     # 0 = выключить агента
AGENT_STEPS = int(os.getenv("AGENT_STEPS", "8"))           # максимум обращений к инструментам за проверку

# Радар: сам ищет новые проекты и промокоды в постах каналов из базы
RADAR = os.getenv("RADAR", "1") == "1"
RADAR_MIN_CHANS = int(os.getenv("RADAR_MIN_CHANS", "2"))     # в скольких разных каналах должен встретиться проект за 7 дней
RADAR_PER_RUN = int(os.getenv("RADAR_PER_RUN", "5"))         # сколько новых проектов за заход отправлять в очередь модерации

# Простой вид проекта: каталог, скрины, описание, ссылка, голоса, комментарии. Тяжёлые блоки анализа скрыты (SIMPLE_UI=0 вернёт их).
SIMPLE_UI = os.getenv("SIMPLE_UI", "1") == "1"
MAX_SHOTS = int(os.getenv("MAX_SHOTS", "8"))
