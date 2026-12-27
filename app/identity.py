"""Canonical identity of Telegram targets, preserving a named Mini App."""
import re
from urllib.parse import urlsplit


def telegram_target(url: str) -> str:
    p = urlsplit(url)
    if (p.hostname or "").lower() not in ("t.me", "telegram.me"):
        return ""
    parts = p.path.strip("/").split("/")
    if not parts or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", parts[0]):
        return ""
    bot = parts[0].lower()
    if len(parts) == 2 and re.fullmatch(r"[A-Za-z0-9_]{1,64}", parts[1]) and not parts[1].isdigit():
        return f"t.me/{bot}/{parts[1].lower()}"
    return f"t.me/{bot}"
