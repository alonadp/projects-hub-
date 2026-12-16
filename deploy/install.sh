#!/usr/bin/env bash
# Установка и обновление без Docker (Debian/Ubuntu). Запуск из папки проекта:  bash deploy/install.sh
# Повторный запуск = обновление (подтянет зависимости и перезапустит сервис).
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

[ -f .env ] || { echo "❌ Нет файла .env — создай его (см. .env.example) и запусти снова"; exit 1; }
# shellcheck disable=SC1091
set -a; . ./.env; set +a
: "${BOT_TOKEN:?В .env не заполнен BOT_TOKEN}"
: "${DOMAIN:?В .env не заполнен DOMAIN}"

SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
RUN_USER="$(id -un)"

echo "▶ Системные пакеты"
$SUDO apt-get update -y
$SUDO apt-get install -y python3 python3-venv python3-pip curl

echo "▶ Python-окружение"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
mkdir -p data

# Необязательно: браузер для сайтов, которые без скриптов пустые. В .env добавь WITH_BROWSER=1 и запусти установку снова (нужно около 300 МБ).
if [ "${WITH_BROWSER:-0}" = "1" ]; then
  echo "▶ Браузер для отрисовки сайтов (Playwright + Chromium)"
  .venv/bin/pip install -q playwright
  $SUDO .venv/bin/playwright install --with-deps chromium
fi

echo "▶ Импорт проектов (seed/projects.json)"
.venv/bin/python -m scripts.import_projects

echo "▶ Сервис systemd (projects-hub)"
$SUDO tee /etc/systemd/system/projects-hub.service >/dev/null <<EOF
[Unit]
Description=Projects Hub (Telegram Mini App + bot)
After=network-online.target
Wants=network-online.target

[Service]
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
# ВАЖНО: один воркер — бот работает через polling внутри процесса
ExecStart=${APP_DIR}/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
$SUDO systemctl daemon-reload
$SUDO systemctl enable projects-hub >/dev/null
$SUDO systemctl restart projects-hub

echo "▶ HTTPS (Caddy)"
BLOCK="${DOMAIN} {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}"
if command -v caddy >/dev/null 2>&1; then
  CADDY_READY=1
elif $SUDO ss -ltnp 2>/dev/null | grep -qE ':(80|443)\s'; then
  CADDY_READY=0
  echo "⚠ Порты 80/443 уже заняты другим веб-сервером. Caddy не ставлю."
  echo "  Настрой в нём прокси для ${DOMAIN} → http://127.0.0.1:8000 (с HTTPS-сертификатом)."
else
  $SUDO apt-get install -y debian-keyring debian-archive-keyring apt-transport-https gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | $SUDO gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | $SUDO tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  $SUDO apt-get update -y
  $SUDO apt-get install -y caddy
  CADDY_READY=1
fi

if [ "${CADDY_READY}" = "1" ]; then
  if [ -s /etc/caddy/Caddyfile ] && ! grep -q "^${DOMAIN}" /etc/caddy/Caddyfile \
     && ! grep -q "^:80" /etc/caddy/Caddyfile; then
    printf '\n%s\n' "$BLOCK" | $SUDO tee -a /etc/caddy/Caddyfile >/dev/null   # у тебя уже есть Caddy — дописываем сайт
  elif ! grep -q "^${DOMAIN}" /etc/caddy/Caddyfile 2>/dev/null; then
    printf '%s\n' "$BLOCK" | $SUDO tee /etc/caddy/Caddyfile >/dev/null        # свежий Caddy с примером-заглушкой
  fi
  $SUDO systemctl enable caddy >/dev/null 2>&1 || true
  $SUDO systemctl reload caddy 2>/dev/null || $SUDO systemctl restart caddy
fi

if command -v ufw >/dev/null 2>&1 && $SUDO ufw status | grep -q "Status: active"; then
  $SUDO ufw allow 80/tcp >/dev/null; $SUDO ufw allow 443/tcp >/dev/null
fi

sleep 3
echo
$SUDO systemctl --no-pager --lines=8 status projects-hub || true
echo
echo "✅ Готово. Открой https://${DOMAIN} и напиши боту /start"
echo "   Логи:      journalctl -u projects-hub -f"
echo "   Обновить:  git pull && bash deploy/install.sh"
