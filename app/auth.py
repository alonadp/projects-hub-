import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

from fastapi import Header, HTTPException

from . import config, db


def validate_init_data(init_data: str, max_age: int = 86400) -> dict | None:
    """Проверка подписи Telegram WebApp initData. Возвращает dict пользователя или None."""
    if not init_data or not config.BOT_TOKEN:
        return None
    try:
        data = dict(parse_qsl(init_data, keep_blank_values=True))
        got_hash = data.pop("hash", None)
        if not got_hash:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got_hash):
            return None
        if time.time() - int(data.get("auth_date", "0")) > max_age:
            return None
        return json.loads(data["user"])
    except Exception:
        return None


async def current_user(
    x_init_data: str = Header(default=""),
    x_dev_user: str = Header(default=""),
) -> dict:
    user = validate_init_data(x_init_data)
    if user is None and config.DEV_MODE and x_dev_user.isdigit():
        user = {"id": int(x_dev_user), "first_name": f"Dev{x_dev_user}", "username": f"dev{x_dev_user}"}
    if user is None:
        raise HTTPException(401, "Открой приложение через Telegram")

    now = int(time.time())
    await db.run(
        """INSERT INTO users(id, username, first_name, photo_url, created_at) VALUES(?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET username=excluded.username,
             first_name=excluded.first_name, photo_url=excluded.photo_url""",
        (user["id"], user.get("username"), user.get("first_name", ""), user.get("photo_url"), now),
    )
    row = await db.q1("SELECT is_banned FROM users WHERE id=?", (user["id"],))
    if row and row["is_banned"]:
        raise HTTPException(403, "Доступ закрыт")
    return {
        "id": user["id"],
        "first_name": user.get("first_name", ""),
        "username": user.get("username"),
        "is_admin": user["id"] in config.ADMIN_IDS,
    }
