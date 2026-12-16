import asyncio
import html
import logging
import time

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)

from . import config, db, monitor, services

log = logging.getLogger("bot")
CAT_NAMES = {k: f"{e} {n}" for k, n, e in config.CATEGORIES}

bot = (
    Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    if config.BOT_TOKEN
    else None
)
dp = Dispatcher()
router = Router()
dp.include_router(router)


def e(s) -> str:
    return html.escape(str(s or ""))


def app_url(pid: int | None = None) -> str:
    return f"{config.WEBAPP_URL}/?p={pid}" if pid else f"{config.WEBAPP_URL}/"


def open_kb(pid: int | None = None, label: str = "🚀 Открыть каталог") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=label, web_app=WebAppInfo(url=app_url(pid)))]]
    )


def is_admin(uid: int) -> bool:
    return uid in config.ADMIN_IDS


# ───────────── уведомления ─────────────
async def notify_users(user_ids, text: str, project_id: int | None = None) -> None:
    if not bot:
        return
    kb = open_kb(project_id, "Открыть проект") if project_id else None
    for uid in user_ids:
        try:
            await bot.send_message(uid, text, reply_markup=kb, disable_web_page_preview=True)
        except (TelegramForbiddenError, TelegramBadRequest):
            pass  # пользователь заблокировал бота
        except Exception:
            log.exception("notify failed for %s", uid)
        await asyncio.sleep(0.05)  # ~20 сообщений/сек, в лимитах Telegram


def moderation_card(p: dict, submitter: dict | None) -> str:
    who = ""
    if submitter:
        who = f'\nОтправил: <a href="tg://user?id={submitter["id"]}">{e(submitter["first_name"] or submitter["id"])}</a>'
    return (
        f"🆕 <b>{e(p['name'])}</b> · {CAT_NAMES.get(p['category'], p['category'])}\n"
        f"{e(p['short_desc'])}\n🔗 {e(p['url'])}"
        + (f"\n✈️ {e(p['tg_url'])}" if p["tg_url"] else "")
        + who
    )


def moderation_kb(pid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"mod:ap:{pid}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"mod:rj:{pid}"),
        ]]
    )


async def notify_admins_new_project(pid: int) -> None:
    if not bot:
        return
    p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
    sub = await db.q1("SELECT id, first_name FROM users WHERE id=?", (p["submitted_by"],))
    for admin in config.ADMIN_IDS:
        try:
            await bot.send_message(admin, moderation_card(p, sub), reply_markup=moderation_kb(pid))
        except Exception:
            log.exception("cannot notify admin %s", admin)


async def approve_project(pid: int) -> dict | None:
    p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
    if not p or p["status"] == "approved":
        return p
    await db.run("UPDATE projects SET status='approved', created_at=? WHERE id=?", (int(time.time()), pid))
    await services.add_event("project_added", pid, p["submitted_by"])
    asyncio.create_task(monitor.check_by_id(pid))
    if p["submitted_by"]:
        await notify_users([p["submitted_by"]], f"✅ Твой проект <b>{e(p['name'])}</b> прошёл модерацию и уже в каталоге.", pid)
    return p


# ───────────── хендлеры ─────────────
@router.message(CommandStart())
async def cmd_start(m: Message, command: CommandObject):
    await db.run(
        """INSERT INTO users(id, username, first_name, created_at) VALUES(?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name""",
        (m.from_user.id, m.from_user.username, m.from_user.first_name, int(time.time())),
    )
    pid = None
    if command.args and command.args.startswith("p_") and command.args[2:].isdigit():
        pid = int(command.args[2:])
    await m.answer(
        "👋 Это каталог проверенных проектов для заработка.\n\n"
        "• рейтинг доверия: голоса, отзывы о выплатах и аптайм\n"
        "• обсуждения и комментарии под каждым проектом\n"
        "• добавь в избранное — и я напишу, если проект упадёт или вернётся\n\n"
        "Жми кнопку ниже 👇",
        reply_markup=open_kb(pid),
    )


@router.message(Command("pending"))
async def cmd_pending(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await db.q("SELECT * FROM projects WHERE status='pending' ORDER BY id LIMIT 10")
    if not rows:
        return await m.answer("Очередь модерации пуста ✨")
    for p in rows:
        sub = await db.q1("SELECT id, first_name FROM users WHERE id=?", (p["submitted_by"],))
        await m.answer(moderation_card(p, sub), reply_markup=moderation_kb(p["id"]))


@router.callback_query(F.data.startswith("mod:"))
async def cb_moderate(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("Нет доступа", show_alert=True)
    _, action, raw = c.data.split(":")
    pid = int(raw)
    p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
    if not p:
        return await c.answer("Проект не найден", show_alert=True)
    if action == "ap":
        await approve_project(pid)
        verdict = "✅ Одобрено"
    else:
        await db.run("UPDATE projects SET status='rejected' WHERE id=?", (pid,))
        if p["submitted_by"]:
            await notify_users([p["submitted_by"]], f"К сожалению, проект <b>{e(p['name'])}</b> не прошёл модерацию.")
        verdict = "❌ Отклонено"
    await c.message.edit_text(f"{c.message.html_text}\n\n<b>{verdict}</b>", reply_markup=None)
    await c.answer(verdict)


@router.message(Command("add"))
async def cmd_add(m: Message, command: CommandObject):
    """/add Название | категория | https://сайт | краткое описание"""
    if not is_admin(m.from_user.id):
        return
    parts = [x.strip() for x in (command.args or "").split("|")]
    if len(parts) < 4 or parts[1] not in config.CATEGORY_KEYS:
        keys = ", ".join(config.CATEGORY_KEYS)
        return await m.answer(
            "Формат:\n<code>/add Название | категория | https://сайт | краткое описание</code>\n"
            f"Категории: <code>{keys}</code>"
        )
    name, cat, url, desc = parts[0], parts[1], services.normalize_url(parts[2]), parts[3]
    pid = await db.run(
        """INSERT INTO projects(name, category, short_desc, url, status, submitted_by, created_at)
           VALUES(?,?,?,?, 'pending', ?, ?)""",
        (name, cat, desc, url, m.from_user.id, int(time.time())),
    )
    await approve_project(pid)
    await m.answer(f"✅ Добавлено: <b>{e(name)}</b> (id {pid})", reply_markup=open_kb(pid, "Открыть проект"))


@router.message(Command("stats"))
async def cmd_stats(m: Message):
    if not is_admin(m.from_user.id):
        return
    s = await db.q1(
        """SELECT (SELECT COUNT(*) FROM users) u,
                  (SELECT COUNT(*) FROM projects WHERE status='approved') p,
                  (SELECT COUNT(*) FROM projects WHERE status='pending') pend,
                  (SELECT COUNT(*) FROM projects WHERE status='approved' AND online=0) down,
                  (SELECT COUNT(*) FROM comments WHERE is_deleted=0) c"""
    )
    await m.answer(
        f"👥 Пользователей: {s['u']}\n📚 Проектов: {s['p']} (на модерации: {s['pend']}, лежат: {s['down']})\n💬 Комментариев: {s['c']}"
    )


@router.message(Command("ban"))
async def cmd_ban(m: Message, command: CommandObject):
    if not is_admin(m.from_user.id) or not (command.args or "").strip().isdigit():
        return
    await db.run("UPDATE users SET is_banned=1 WHERE id=?", (int(command.args),))
    await m.answer("Пользователь заблокирован в приложении.")


async def run_bot() -> None:
    if not bot:
        log.warning("BOT_TOKEN не задан — бот не запущен")
        return
    try:
        if config.WEBAPP_URL:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Каталог", web_app=WebAppInfo(url=app_url()))
            )
    except Exception:
        log.exception("menu button")
    await dp.start_polling(bot, handle_signals=False)
