# Projects Hub — соцсеть проверенных проектов для заработка

Telegram Mini App + бот. Один Python-процесс: FastAPI (API и Mini App) + aiogram 3 (бот, polling) + SQLite + фоновый мониторинг.

## Что умеет
- **Каталог** с категориями, поиском и сортировкой (доверие / новые / популярные / обсуждаемые)
- **Индекс доверия 0–100**: голоса 👍/👎 (30%) + вердикты «Платит / Не платит / Скам» (45%) + аптайм за 7 дней (25%). Пока голосов мало — оценка держится около середины. Если проект лежит — потолок 45, при массовых жалобах на скам — потолок 25
- **Авто-мониторинг**: раз в 10 минут проверяет сайты проектов. 3 неудачи подряд = «не отвечает», бот пишет всем, у кого проект в избранном (и когда он вернётся)
- **Соцсеть**: комментарии, ответы, лайки, лента событий, рейтинг людей (карма = комментарии + 2×лайки)
- **Добавление проектов пользователями** → модерация прямо в боте кнопками ✅/❌
- Админ-команды бота: `/pending`, `/add`, `/stats`, `/ban <id>`

## Запуск на сервере (Docker)
1. Создай бота в @BotFather, возьми токен. Узнай свой ID у @userinfobot.
2. Домен → A-запись на IP сервера (Mini App требует HTTPS, Caddy выпустит сертификат сам).
3. ```bash
   git clone <твой-репозиторий> hub && cd hub
   cp .env.example .env && nano .env   # BOT_TOKEN, WEBAPP_URL=https://твой-домен, ADMIN_IDS, DOMAIN
   docker compose up -d --build
   ```
4. Напиши боту `/start`. Кнопка меню «Каталог» уже настроена автоматически.
5. Добавь первые проекты: `/add Название | категория | https://сайт | краткое описание`
   Категории: `sms traffic mining airdrop tgapps bots tasks games other`

Обновление: `git pull && docker compose up -d --build`. База лежит в `./data/app.db` — это и бэкап (просто копируй файл).

## Запуск без Docker (systemd + Caddy)
```bash
git clone <репозиторий> projects-hub && cd projects-hub
cp .env.example .env && nano .env     # BOT_TOKEN, ADMIN_IDS, DOMAIN, WEBAPP_URL
bash deploy/install.sh
```
Скрипт ставит Python-окружение, сервис `projects-hub` и HTTPS через Caddy (если 80/443 заняты другим веб-сервером — подскажет, что настроить). Обновление: `git pull && bash deploy/install.sh`. Логи: `journalctl -u projects-hub -f`.

## Добавление проектов пачкой
Проекты лежат в `seed/projects.json` (поля: `name`, `category`, `url`, `tg_url`, `short_desc`, `description`). При каждом `bash deploy/install.sh` они импортируются в каталог; повторный импорт ничего не дублирует (совпадение по `url`).

## Локальная проверка без Telegram
```bash
pip install -r requirements.txt
DEV_MODE=1 python -m scripts.seed
DEV_MODE=1 uvicorn app.main:app --port 8000
# открой http://localhost:8000/?dev=1   (dev=ID — это «вошёл как пользователь ID»)
```

## Важно
- **Один воркер uvicorn** (бот на polling). Не ставь `--workers 2`.
- Мониторинг проверяет **доступность сайта**, а не факт выплат — за выплаты отвечают голоса людей.
- Для ссылок `t.me/...` проверка эвристическая (ищет блок названия на странице); пару циклов понаблюдай за ложными «упал».
- `DEV_MODE=1` отключает проверку подписи Telegram — только локально.

## Структура
```
app/      main.py (запуск) · api.py (эндпоинты) · bot.py (бот и модерация) · monitor.py (аптайм)
          services.py (рейтинг) · auth.py (проверка initData) · db.py (схема SQLite)
webapp/   index.html · style.css · app.js  (vanilla JS)
```
