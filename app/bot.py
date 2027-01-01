import asyncio
import html
import logging
import re
import os
import time

import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    PreCheckoutQuery,
    WebAppInfo,
)

from . import check, config, db, deals, ingest, lapsha, jobs, monitor, notion_import, services, siteinfo, starter, social, webintel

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


def start_kb(pid: int | None = None) -> InlineKeyboardMarkup:
    kb = open_kb(pid)
    kb.inline_keyboard.append([InlineKeyboardButton(text="🆘 Попал на скам?", callback_data="sos")])
    if config.DEALS_ENABLED:
        kb.inline_keyboard.append([InlineKeyboardButton(text="🎁 Халява", callback_data="hal:menu")])
    return kb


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


async def _analyze_quiet(pid: int) -> None:
    try:
        await siteinfo.analyze(pid)
        await webintel.analyze(pid)
    except Exception:
        log.exception("site analyze %s", pid)


async def approve_project(pid: int) -> dict | None:
    p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
    if not p or p["status"] == "approved":
        return p
    if p["status"] == "archived":
        return None
    await db.run("UPDATE projects SET status='approved', created_at=? WHERE id=?", (int(time.time()), pid))
    if p["category"] in ("author","community"):
        return p
    await services.add_event("project_added", pid, p["submitted_by"])
    asyncio.create_task(monitor.check_by_id(pid))
    asyncio.create_task(_analyze_quiet(pid))
    pro = await db.q("SELECT id FROM users WHERE pro_until>? AND is_banned=0", (int(time.time()),))
    pro_ids = [r["id"] for r in pro if r["id"] != p["submitted_by"]]
    if pro_ids:
        asyncio.create_task(notify_users(pro_ids, f"🆕 PRO-алерт: в каталоге новый проект <b>{e(p['name'])}</b> · {CAT_NAMES.get(p['category'], '')}\n{e(p['short_desc'])}", pid))
    if p["submitted_by"] and p["submitted_by"] not in config.ADMIN_IDS:
        await notify_users([p["submitted_by"]], f"✅ Твой проект <b>{e(p['name'])}</b> прошёл модерацию и уже в каталоге.", pid)
    return p


# ───────────── хендлеры ─────────────
@router.message(CommandStart())
async def cmd_start(m: Message, command: CommandObject):
    is_new = not await db.q1("SELECT 1 x FROM users WHERE id=?", (m.from_user.id,))
    await db.run(
        """INSERT INTO users(id, username, first_name, created_at) VALUES(?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name""",
        (m.from_user.id, m.from_user.username, m.from_user.first_name, int(time.time())),
    )
    pid = None
    if command.args and command.args.startswith("p_") and command.args[2:].isdigit():
        pid = int(command.args[2:])
    if is_new and command.args and command.args.startswith("r_") and command.args[2:].isdigit():
        inviter = await social.register_ref(m.from_user.id, int(command.args[2:]))
        if inviter:
            await notify_users([inviter], f"🎉 По твоей ссылке пришёл новый участник. +{social.XP['ref']} XP.")
    await m.answer(
        "📡 <b>RADARAPPS</b>\n"
        "Помогаю узнать о проекте до того, как ты вложишь деньги или время.\n\n"
        "<b>Перешли мне рекламный пост</b>: покажу уловки в тексте и проверю ссылку.\n"
        "Или просто пришли ссылку на сайт или бота.\n\n"
        "<i>Реклама не меняет оценку и не скрывает жалобы.</i>",
        reply_markup=start_kb(pid),
    )


# Only a configured Radarapps admin may connect a private support group.
@router.message(Command("supportchat"))
async def cmd_supportchat(m: Message):
    if not m.from_user or not is_admin(m.from_user.id):
        return
    if m.chat.type not in ("group", "supergroup") or m.chat.username:
        await m.answer("Создай закрытую группу поддержки, добавь сюда Radarapps и отправь /supportchat в этой группе.")
        return
    member = await m.bot.get_chat_member(m.chat.id, m.from_user.id)
    if member.status not in ("administrator", "creator"):
        await m.answer("Подключить чат может только его администратор.")
        return
    # Sending to this actual group proves that the bot can post there.
    await m.answer("Проверка связи: Radarapps может писать сюда.")
    await db.run("INSERT INTO support_chat(singleton,chat_id) VALUES(1,?) "
                 "ON CONFLICT(singleton) DO UPDATE SET chat_id=excluded.chat_id", (m.chat.id,))
    await m.answer("✅ Чат поддержки подключён. Сюда будут приходить предложения проектов. "
                   "Сам каталог они не изменяют.")


# ───────────── помощь и разбор постов ─────────────
SOS_TEXT = (
    "🆘 <b>Попал на скам? Действуй сейчас</b>\n\n"
    "<b>1. Останови контакт и платежи.</b> Не доплачивай за вывод, налог, разблокировку или возврат. Не переходи по новым ссылкам и не подписывай транзакции.\n\n"
    "<b>2. Деньги или карта.</b> Если передавал данные карты, заморозь её и свяжись с банком через официальное приложение или номер на карте. Сообщи о мошенничестве, попроси остановить перевод или оспорить операцию. Если отправил крипту, сообщи бирже/сервису, предоставь сеть, адрес и TXID. Возврат не гарантирован.\n\n"
    "<b>3. Кошелёк.</b> Подключал сайт — отключи его. Подписывал разрешения — проверь и отзови подозрительные разрешения в официальных инструментах для своей сети: отключение сайта само по себе их не отменяет. Если раскрыл сид-фразу/ключ, создай новый независимый кошелёк на чистом устройстве и перенеси оставшиеся средства, если это безопасно. Старый не используй и не пополняй ради комиссии, если средства автоматически списываются.\n\n"
    "<b>4. Telegram и пароли.</b> С доверенного устройства заверши незнакомые сеансы (Настройки → Устройства), включи двухэтапную проверку и защити почту восстановления. Смени повторно использованные пароли. Предупреди контакты, если от твоего имени пишут мошенники.\n\n"
    "<b>5. Удалённый доступ.</b> Если дал доступ к устройству, отключи его от интернета, удали программу удалённого доступа и проверь устройство. Меняй пароли с другого, чистого устройства.\n\n"
    "<b>6. Сохрани доказательства.</b> Скриншоты переписки, ссылки, чеки, даты, суммы, адреса кошельков и TXID. Пожалуйся в Telegram/на платформе и обратись в полицию или подразделение по киберпреступлениям своей страны. Не выкладывай данные карты, пароли или сид-фразы.\n\n"
    "⚠️ Не плати незнакомцам за «гарантированный возврат»."
)
SOS_RE = re.compile(r"(?:меня\s+)?(?:кинули|обманули|развели)|попал[а]?\s+на\s+скам|украли\s+(?:деньги|аккаунт|кошел)", re.I)


@router.message(Command("sos"))
async def cmd_sos(m: Message):
    if m.chat.type == "private":
        await m.answer(SOS_TEXT, disable_web_page_preview=True)


@router.callback_query(F.data == "sos")
async def cb_sos(c: CallbackQuery):
    await c.answer()
    await c.message.answer(SOS_TEXT, disable_web_page_preview=True)


@router.message(F.text, lambda m: m.chat.type == "private" and not m.forward_origin and len(m.text) <= 80
                and not ingest.extract_urls(m.text) and bool(SOS_RE.search(m.text)))
async def on_sos_words(m: Message):
    await m.answer(SOS_TEXT, disable_web_page_preview=True)


@router.message(Command("pendingnotion"))
async def cmd_pendingnotion(m: Message):
    if not is_admin(m.from_user.id) or m.chat.type != "private":
        return
    mode = (m.text or "").partition(" ")[2].strip().lower()
    mode = mode if mode in ("cards", "uncertain") else "all"
    total = await notion_import.review_queue(mode, limit=None)
    rows = total[:10]
    if not rows:
        return await m.answer("В этой очереди карточек больше нет. /pendingnotion — все; /pendingnotion cards — банки и криптокарты; /pendingnotion uncertain — ручная проверка.")
    await m.answer(f"Notion: {len(total)} проектов на утверждении. Показываю до 10.\n"
                   "/pendingnotion cards — банки и криптокарты; /pendingnotion uncertain — ручная проверка.")
    for p in rows:
        warning = "\n⚠️ Нужна ручная проверка перед публикацией." if p["kind"] == "manual" else ""
        note = f"\n📅 Пост: {e(p['post_date'] or 'дата неизвестна')}\n🔎 {e(p['reason'])}{warning}"
        if p["source"]:
            note += f'\n<a href="{e(p["source"])}">Исходный пост</a>'
        await m.answer(moderation_card(p, None) + note, reply_markup=moderation_kb(p["id"]), disable_web_page_preview=True)


@router.message(Command("pending"))
async def cmd_pending(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await db.q("SELECT * FROM projects WHERE status='pending' AND id NOT IN (SELECT project_id FROM notion_review) ORDER BY id LIMIT 10")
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
        flag = await db.q1("SELECT kind FROM notion_review WHERE project_id=?", (pid,))
        if flag and flag["kind"] == "risk":
            return await c.answer("Есть сигналы риска. Сначала перепроверь проект.", show_alert=True)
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


# ───────────── заявки владельцев, пруфы ─────────────
def _who(u: dict | None) -> str:
    return f'<a href="tg://user?id={u["id"]}">{e(u["first_name"] or u["id"])}</a>' if u else "—"


async def notify_admins_claim(pid: int, uid: int, note: str) -> None:
    if not bot:
        return
    p = await db.q1("SELECT name, url FROM projects WHERE id=?", (pid,))
    u = await db.q1("SELECT id, first_name FROM users WHERE id=?", (uid,))
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"own:ap:{pid}:{uid}"),
        InlineKeyboardButton(text="❌ Отказать", callback_data=f"own:rj:{pid}:{uid}"),
    ]])
    for admin in config.ADMIN_IDS:
        try:
            await bot.send_message(
                admin, f"🔑 Заявка на владение: <b>{e(p['name'])}</b>\n🔗 {e(p['url'])}\nОт: {_who(u)}\n«{e(note) or 'без комментария'}»",
                reply_markup=kb, disable_web_page_preview=True)
        except Exception:
            log.exception("claim notify")


async def notify_admins_proof(rid: int) -> None:
    if not bot:
        return
    import os
    from .api import PROOF_DIR
    r = await db.q1("SELECT * FROM proofs WHERE id=?", (rid,))
    p = await db.q1("SELECT name FROM projects WHERE id=?", (r["project_id"],))
    u = await db.q1("SELECT id, first_name FROM users WHERE id=?", (r["user_id"],))
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Принять", callback_data=f"prf:ap:{rid}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"prf:rj:{rid}"),
    ]])
    with open(os.path.join(PROOF_DIR, r["file"]), "rb") as f:
        data = f.read()
    for admin in config.ADMIN_IDS:
        try:
            await bot.send_photo(
                admin, BufferedInputFile(data, filename=r["file"]),
                caption=f"📷 {'Пруф выплаты' if r['kind']=='payout' else 'Скриншот опыта (не пруф выплаты)'} к <b>{e(p['name'])}</b> от {_who(u)}\n{e(r['note'])}", reply_markup=kb)
        except Exception:
            log.exception("proof notify")


async def _finish(c: CallbackQuery, verdict: str) -> None:
    try:
        if c.message.photo:
            await c.message.edit_caption(caption=f"{c.message.html_text}\n\n<b>{verdict}</b>", reply_markup=None)
        else:
            await c.message.edit_text(f"{c.message.html_text}\n\n<b>{verdict}</b>", reply_markup=None)
    except TelegramBadRequest:
        pass
    await c.answer(verdict)


@router.callback_query(F.data.startswith("own:"))
async def cb_owner(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("Нет доступа", show_alert=True)
    _, action, pid, uid = c.data.split(":")
    pid, uid = int(pid), int(uid)
    p = await db.q1("SELECT name, owner_id FROM projects WHERE id=?", (pid,))
    if action == "ap":
        if p["owner_id"] and p["owner_id"] != uid:
            return await c.answer("У проекта уже другой владелец", show_alert=True)
        await db.run("UPDATE projects SET owner_id=? WHERE id=?", (uid, pid))
        await db.run("UPDATE claims SET status='approved' WHERE project_id=? AND user_id=?", (pid, uid))
        await notify_users([uid], f"🔑 Ты подтверждён как владелец <b>{e(p['name'])}</b>. Открой проект — там появился кабинет.", pid)
        await _finish(c, "✅ Подтверждено")
    else:
        await db.run("UPDATE claims SET status='rejected' WHERE project_id=? AND user_id=?", (pid, uid))
        await notify_users([uid], f"Заявку на владение <b>{e(p['name'])}</b> отклонили.")
        await _finish(c, "❌ Отказано")


@router.callback_query(F.data.startswith("prf:"))
async def cb_proof(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("Нет доступа", show_alert=True)
    _, action, rid = c.data.split(":")
    r = await db.q1("SELECT * FROM proofs WHERE id=?", (int(rid),))
    if not r or r["status"] != "pending":
        return await c.answer("Уже обработано", show_alert=True)
    if action == "ap":
        changed = await db.run_rc("UPDATE proofs SET status='approved' WHERE id=? AND status='pending'", (r["id"],))
        if not changed:
            return await c.answer("Уже обработано", show_alert=True)
        if r["kind"] != "payout":
            await notify_users([r["user_id"]], "📷 Твой скриншот опубликован в карточке проекта.", r["project_id"])
            return await _finish(c, "✅ Принято")
        # Только пруф выплаты = подтверждение, что проект платит
        await db.run(
            """INSERT INTO verdicts(project_id, user_id, verdict, ts) VALUES(?,?, 'paid', ?)
               ON CONFLICT(project_id, user_id) DO UPDATE SET verdict='paid', ts=excluded.ts""",
            (r["project_id"], r["user_id"], int(time.time())))
        await social.award(r["user_id"], f"proof:{r['id']}", social.XP["proof"])
        await notify_users([r["user_id"]], f"🧾 Твой пруф принят! +{social.XP['proof']} XP, отзыв «платит» теперь весит больше.", r["project_id"])
        from . import live_radar
        watchers = [uid for uid in await live_radar.followers(r["project_id"]) if uid != r["user_id"]]
        if watchers:
            asyncio.create_task(notify_users(watchers, "📡 Новый пруф выплаты принят модератором. Это не гарантия будущих выплат.", r["project_id"]))
        await _finish(c, "✅ Принято")
    else:
        await db.run("UPDATE proofs SET status='rejected' WHERE id=?", (r["id"],))
        await notify_users([r["user_id"]], "Скриншот не прошёл модерацию." if r["kind"] != "payout" else "Твой пруф не приняли: на скрине должна быть видна выплата.")
        await _finish(c, "❌ Отклонено")


# ───────────── платежи Telegram Stars ─────────────
DAYS = {"feature7": 7, "feature30": 30, "pro": 30}


async def apply_purchase(uid: int, kind: str, pid: int | None, stars: int, charge_id: str) -> tuple[str, bool]:
    """Применить покупку один раз; вернуть сообщение и признак нового платежа."""
    if not charge_id or not charge_id.strip():
        raise ValueError("Не указан идентификатор платежа")
    if kind not in config.PRICES or stars <= 0:
        raise ValueError("Некорректная покупка")
    if (kind == "pro" and pid is not None) or (kind != "pro" and not pid):
        raise ValueError("Некорректный проект покупки")

    # Отдельное соединение: db.run делает commit каждой операции, поэтому нельзя
    # использовать его внутри общей транзакции. BEGIN IMMEDIATE сериализует
    # проверку charge_id, запись операции и выдачу даже при повторной доставке.
    async with aiosqlite.connect(config.DB_PATH, timeout=5) as tx:
        tx.row_factory = aiosqlite.Row
        await tx.execute("PRAGMA foreign_keys=ON")
        try:
            await tx.execute("BEGIN IMMEDIATE")
            async with tx.execute(
                "SELECT user_id,kind,project_id,stars FROM payments WHERE charge_id=?", (charge_id,)
            ) as cur:
                previous = await cur.fetchall()
            if previous:
                # Не трогаем исторические дубли и возвращённые платежи. Даже
                # несовпадающий повтор не должен начислить услугу или раскрыть
                # данные другого пользователя.
                if any(tuple(row) != (uid, kind, pid, stars) for row in previous):
                    raise ValueError("Несовпадение параметров повторного платежа")
                await tx.rollback()
                return "Эта оплата уже обработана. Повторного начисления не будет.", False

            if kind == "pro":
                async with tx.execute("SELECT pro_until FROM users WHERE id=?", (uid,)) as cur:
                    u = await cur.fetchone()
                if u is None:
                    raise ValueError("Пользователь не найден")
            else:
                async with tx.execute("SELECT name,featured_until FROM projects WHERE id=?", (pid,)) as cur:
                    p = await cur.fetchone()
                if p is None:
                    raise ValueError("Проект не найден")

            now = int(time.time())
            await tx.execute(
                "INSERT INTO payments(user_id,kind,project_id,stars,charge_id,status,ts) VALUES(?,?,?,?,?,'paid',?)",
                (uid, kind, pid, stars, charge_id, now))
            if kind == "pro":
                until = max(now, u["pro_until"]) + DAYS[kind] * 86400
                await tx.execute("UPDATE users SET pro_until=? WHERE id=?", (until, uid))
                text = "⚡ PRO активирован на 30 дней: алерты о новых проектах и падениях, х3 лимит добавления."
            elif kind.startswith("feature"):
                until = max(now, p["featured_until"]) + DAYS[kind] * 86400
                await tx.execute("UPDATE projects SET featured_until=? WHERE id=?", (until, pid))
                text = f"🚀 <b>{e(p['name'])}</b> теперь в блоке «Рекомендуем» на {DAYS[kind]} дн."
            else:  # verify
                await tx.execute("UPDATE projects SET verify_requested=1 WHERE id=?", (pid,))
                text = f"🛡 Заявка на значок «Проверено» для <b>{e(p['name'])}</b> принята. Мы проверим проект и ответим. Если откажем, вернём звёзды."
            await tx.commit()
        except BaseException:
            # Включая отмену: запись покупки и изменение услуги не расходятся.
            await tx.rollback()
            raise

    # Сетевые вызовы вне транзакции и только для новой покупки.
    if kind == "verify":
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Выдать значок", callback_data=f"ver:ap:{pid}"),
            InlineKeyboardButton(text="↩️ Отказ + возврат ⭐", callback_data=f"ver:rj:{pid}"),
        ]])
        for admin in config.ADMIN_IDS:
            try:
                await bot.send_message(admin, f"🛡 Запрос значка «Проверено»: <b>{e(p['name'])}</b> (id {pid}), оплачено {stars}⭐. Проверь проект и реши.", reply_markup=kb)
            except Exception:
                pass
    return text, True


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    kind, _, raw = q.invoice_payload.partition(":")
    ok = kind in config.PRICES
    if ok and kind != "pro":
        # Invoice links can outlive their project. Reject stale links before charging.
        p = await db.q1("SELECT status FROM projects WHERE id=?", (int(raw),)) if raw.isdigit() else None
        ok = bool(p and p["status"] == "approved")
    await q.answer(ok=ok, error_message=None if ok else "Товар или проект больше недоступен")


@router.message(F.successful_payment)
async def got_payment(m: Message):
    sp = m.successful_payment
    kind, _, raw = sp.invoice_payload.partition(":")
    pid = int(raw) if raw.isdigit() and int(raw) else None
    is_new = False
    try:
        text, is_new = await apply_purchase(m.from_user.id, kind, pid, sp.total_amount, sp.telegram_payment_charge_id)
    except Exception:
        log.exception("apply_purchase failed")
        text = "Оплата прошла, но возникла ошибка. Напиши админу — всё исправим или вернём звёзды."
    await m.answer(text, reply_markup=open_kb(pid, "Открыть проект") if pid else open_kb())
    if not is_new:
        return
    for admin in config.ADMIN_IDS:
        try:
            await bot.send_message(admin, f"💰 +{sp.total_amount}⭐ · {config.PRODUCT_NAMES.get(kind, kind)} · {_who({'id': m.from_user.id, 'first_name': m.from_user.first_name})}")
        except Exception:
            pass


@router.callback_query(F.data.startswith("ver:"))
async def cb_verify(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("Нет доступа", show_alert=True)
    _, action, raw = c.data.split(":")
    pid = int(raw)
    p = await db.q1("SELECT name, owner_id, verify_requested FROM projects WHERE id=?", (pid,))
    if not p or not p["verify_requested"]:
        return await c.answer("Запрос уже обработан", show_alert=True)
    await db.run("UPDATE projects SET verify_requested=0 WHERE id=?", (pid,))
    if action == "ap":
        await db.run("UPDATE projects SET verified=1 WHERE id=?", (pid,))
        if p["owner_id"]:
            await notify_users([p["owner_id"]], f"🛡 <b>{e(p['name'])}</b> получил значок «Проверено командой».", pid)
        return await _finish(c, "✅ Значок выдан")
    pay = await db.q1("SELECT * FROM payments WHERE project_id=? AND kind='verify' AND status='paid' ORDER BY id DESC LIMIT 1", (pid,))
    if pay:
        try:
            await bot.refund_star_payment(user_id=pay["user_id"], telegram_payment_charge_id=pay["charge_id"])
            await db.run("UPDATE payments SET status='refunded' WHERE id=?", (pay["id"],))
            await notify_users([pay["user_id"]], f"По проекту <b>{e(p['name'])}</b> значок не выдан. Звёзды ({pay['stars']}⭐) возвращены.")
        except Exception:
            log.exception("refund failed")
            return await c.answer("Не удалось вернуть звёзды — верни вручную", show_alert=True)
    await _finish(c, "↩️ Отказ, звёзды возвращены")


# ───────────── админ-команды ─────────────
@router.message(Command("feature"))
async def cmd_feature(m: Message, command: CommandObject):
    """/feature <id проекта> <дней> — выдать «Рекомендуем» вручную (0 — снять)"""
    if not is_admin(m.from_user.id):
        return
    a = (command.args or "").split()
    if len(a) != 2 or not all(x.isdigit() for x in a):
        return await m.answer("Формат: <code>/feature 12 7</code> (id проекта, дней; 0 — снять)")
    pid, days = int(a[0]), int(a[1])
    until = int(time.time()) + days * 86400 if days else 0
    await db.run("UPDATE projects SET featured_until=? WHERE id=?", (until, pid))
    await m.answer("Готово.")


@router.message(Command("verify"))
async def cmd_verify(m: Message, command: CommandObject):
    """/verify <id> — выдать/снять значок «Проверено»"""
    if not is_admin(m.from_user.id) or not (command.args or "").strip().isdigit():
        return
    pid = int(command.args)
    p = await db.q1("SELECT verified FROM projects WHERE id=?", (pid,))
    if not p:
        return await m.answer("Нет такого проекта")
    await db.run("UPDATE projects SET verified=?, verify_requested=0 WHERE id=?", (0 if p["verified"] else 1, pid))
    await m.answer("Значок снят." if p["verified"] else "Значок выдан.")


@router.message(Command("pro"))
async def cmd_pro(m: Message, command: CommandObject):
    """/pro <user_id> <дней> — выдать PRO вручную"""
    if not is_admin(m.from_user.id):
        return
    a = (command.args or "").split()
    if len(a) != 2 or not all(x.isdigit() for x in a):
        return await m.answer("Формат: <code>/pro 123456789 30</code>")
    uid, days = int(a[0]), int(a[1])
    await db.run("UPDATE users SET pro_until=? WHERE id=?", (int(time.time()) + days * 86400 if days else 0, uid))
    await m.answer("Готово.")


@router.message(Command("owner"))
async def cmd_owner(m: Message, command: CommandObject):
    """/owner <id проекта> <id пользователя> — назначить владельца (0 — снять)"""
    if not is_admin(m.from_user.id):
        return
    a = (command.args or "").split()
    if len(a) != 2 or not all(x.isdigit() for x in a):
        return await m.answer("Формат: <code>/owner 12 123456789</code> (0 — снять владельца)")
    await db.run("UPDATE projects SET owner_id=? WHERE id=?", (int(a[1]) or None, int(a[0])))
    await m.answer("Готово.")


@router.message(Command("dash"))
async def cmd_dash(m: Message):
    if not is_admin(m.from_user.id):
        return
    await m.answer(await jobs.dashboard_text())


@router.message(Command("backup"))
async def cmd_backup(m: Message):
    if not is_admin(m.from_user.id):
        return
    try:
        path = await jobs.make_backup()
        with open(path, "rb") as f:
            await m.answer_document(BufferedInputFile(f.read(), path.rsplit("/", 1)[-1]), caption="💾 Бэкап базы")
    except Exception:
        log.exception("backup")
        await m.answer("Не получилось, смотри логи сервера.")


@router.message(Command("analyze"))
async def cmd_analyze(m: Message, command: CommandObject):
    """/fact id вывод|вложения|сложность|скорость|чек … — паспорт проекта\n/shots id — добавить скрины проекту (потом присылай фото)\n/analyze id — прочитать сайт проекта ИИ · /web id — отзывы из сети и сохранить заявленные условия"""
    if not is_admin(m.from_user.id):
        return
    arg = (command.args or "").strip()
    if not arg.isdigit():
        return await m.answer("Формат: <code>/analyze id_проекта</code>")
    await bot.send_chat_action(m.chat.id, "typing")
    r = await siteinfo.analyze(int(arg), force=True)
    text = {"ok": "✅ Готово, условия появились на странице проекта.", "no_key": "Не задан ANTHROPIC_API_KEY.",
            "no_page": "Не получилось прочитать сайт (закрыт, пустой или недоступен).", "no_data": "ИИ не ответил, попробуй позже.",
            "skip": "Проект не найден."}[r]
    await m.answer(text)


@router.message(Command("web"))
async def cmd_web(m: Message, command: CommandObject):
    """/web id — собрать отзывы из интернета и данные Telegram-канала по проекту"""
    if not is_admin(m.from_user.id):
        return
    arg = (command.args or "").strip()
    if not arg.isdigit():
        return await m.answer("Формат: <code>/web id_проекта</code>")
    await bot.send_chat_action(m.chat.id, "typing")
    r = await webintel.analyze(int(arg), force=True)
    p = await services.get_project(int(arg), 0)
    if r != "ok" or not p or not p["ext"]:
        return await m.answer({"no_key": "Не задан ANTHROPIC_API_KEY и нет входа Telethon.", "no_data": "Ничего не получилось найти, попробую снова завтра.",
                               "skip": "Проект не найден."}.get(r, "Не вышло."))
    w, t = p["ext"].get("web"), p["ext"].get("tg")
    lines = [f"🌐 <b>{e(p['name'])}</b>: доверие теперь {p['trust']}/100, риск {p['risk']['score']}/100"]
    if w:
        lines.append(f"В сети: {w['verdict']}. {e(w['summary'])}")
    if t:
        lines.append(f"@{e(t['username'])} ({t.get('kind', '')}): подписчиков {t.get('subs', '—')}, возраст {t.get('age_days', '—')} дн., постов за 30 дней: {t.get('posts_30d', '—')}")
    await m.answer("\n".join(lines), disable_web_page_preview=True)


@router.message(Command("trace"))
async def cmd_trace(m: Message, command: CommandObject):
    """/trace ссылка — показать, что делает агент и где поиск ломается (только админ)"""
    if not is_admin(m.from_user.id):
        return
    from . import agent, check, config as cfg, tgindex, userbot
    raw = (command.args or "").strip()
    if not raw:
        return await m.answer("Формат: <code>/trace t.me/имя_бота</code> или <code>/trace site.com</code>")
    await m.answer("Запускаю диагностику, это до 1-2 минут.")
    try:
        url, key, name = check.parse_target(raw)
    except Exception:
        return await m.answer("Не поняла ссылку.")
    subject = webintel._host(url) if key.startswith("t.me/") else key
    lines = [f"Агент: провайдер {agent.provider() or 'нет'}, включён: {agent.enabled()}, WEB_FREE={int(cfg.WEB_FREE)}",
             f"Telethon: {'есть вход' if userbot.CLIENT else 'НЕТ входа'}, каналов в базе: {await tgindex.count()}"]
    if userbot.CLIENT:
        lines.append("Поиск по всем постам Telegram: " + await tgindex.quota(userbot.CLIENT))
    try:
        n = len(await asyncio.wait_for(webintel._search("test"), 40))
    except Exception as ex:
        n = f"ошибка {type(ex).__name__}"
    lines.append(f"Веб-поиск с сервера (тестовый запрос): результатов {n}" + (" ← поисковики не отвечают" if n == 0 else ""))
    trace: list = []
    res = await agent.run(name, subject, trace=trace) if agent.enabled() else None
    lines += ["", "Шаги агента:"] + (trace or ["агент не запускался или ничего не вызывал"])
    lines.append("")
    lines.append("Результат: " + (f"{res['verdict']}, выплаты {res.get('payout_status')}, источников {len(res['sources'])}" if res else "нет (агент не дал корректный ответ)"))
    text = "\n".join(e(x) for x in lines)
    for i in range(0, len(text), 3500):
        await m.answer(text[i:i + 3500])


@router.message(Command("radar"))
async def cmd_radar(m: Message):
    """/radar — найти новые проекты в постах каналов из базы и отправить в очередь модерации"""
    if not is_admin(m.from_user.id):
        return
    from . import radar, tgindex
    chans = await tgindex.count()
    if not chans:
        return await m.answer("База каналов пустая, радару нечего читать. Добавь каналы: <code>/watch @канал</code> или <code>/discover 30 заработок бот</code>")
    await m.answer(f"Ищу новые проекты в постах {chans} каналов за 7 дней…")
    res = await radar.run()
    if not res["found"]:
        return await m.answer("Новых проектов, которые упоминают в нескольких каналах, пока нет. Чем больше каналов в базе, тем больше находок.")
    lines = [f"• {e(c['url'])}: каналов {c['chans']}, {'в очереди' if c['status'] == 'created' else 'уже есть' if c['status'] == 'duplicate' else 'не похоже на проект'}" for c in res["candidates"]]
    more = res["found"] - len(res["candidates"])
    await m.answer(f"Нашла кандидатов: {res['found']}, отправила на модерацию: {res['created']}.\n" + "\n".join(lines) + (f"\n…ещё {more}, запусти /radar снова" if more > 0 else ""), disable_web_page_preview=True)


@router.message(Command("promo"))
async def cmd_promo(m: Message, command: CommandObject):
    """/promo — промокоды, которые встретились в каналах из базы за две недели"""
    if not is_admin(m.from_user.id):
        return
    from . import radar
    query = (command.args or "").strip()
    if query:
        try:
            result = await radar.search_promos(query, 10)
            rows = result["promos"]
        except ValueError as err:
            return await m.answer(e(err))
    else:
        await radar.collect_promos()
        rows = await radar.promo_list(15)
    if not rows:
        if query and result.get("network_timeout"):
            return await m.answer("В базе свежих кодов нет, а внешний поиск не успел ответить. Попробуй позже или добавь публичный канал через /watch.")
        return await m.answer(f"Свежих кодов не нашла. Совпавших постов: {result['checked']}, страниц публичных каналов проверено: {result.get('web_pages', 0)}. Это не значит, что кодов нет. Попробуй точную ссылку или название." if query else "Промокодов пока не нашла. Можно искать по приложению: /promo название")
    out = []
    for r in rows:
        age = max(0, (int(time.time()) - r["last_ts"]) // 86400)
        kind = "🎮 Ежедневный шифр (проверь дату) · " if r.get("kind") == "cipher" else "🎟 "
        out.append(f"{kind}<code>{e(r['code'])}</code> · {e(r['service'] or 'сервис не определён')} · каналов {r['chans']}, {age} дн. назад\n<i>{e(r['context'])}</i>\n<a href=\"{e(r['source'], quote=True)}\">Исходный пост</a>")
    title = "🎟 Игровые коды из открытых постов (активация не проверена):\n\n"
    for i in range(0, len(out), 5):
        await m.answer(title + "\n\n".join(out[i:i+5]), disable_web_page_preview=True)


@router.message(Command("watch"))
async def cmd_watch(m: Message, command: CommandObject):
    """/watch @канал1 @канал2 … — копить посты каналов для анализа аппок (без вступления)"""
    if not is_admin(m.from_user.id):
        return
    from . import tgindex, userbot
    raws = [x for x in (command.args or "").replace(",", " ").split() if x]
    if not userbot.CLIENT:
        return await m.answer("Нет входа Telethon. Нужны TG_API_ID, TG_API_HASH и вход через tg_login.")
    if not raws:
        return await m.answer("Формат: <code>/watch @канал1 @канал2</code>. Можно сразу много, через пробел. Список: /watchlist")
    raws = raws[:40]
    await m.answer(f"Добавляю {len(raws)} каналов (без вступления), по одному с паузами (около {len(raws) * 8} с). Напишу, когда закончу.")

    async def job():
        res = await tgindex.add_many(userbot.CLIENT, raws)
        ok = [f"✅ {e(r)}: {msg}" for r, good, msg in res if good]
        bad = [f"❌ {e(r)}: {e(msg)}" for r, good, msg in res if not good]
        await m.answer("\n".join(ok + bad) + f"\n\nКаналов в базе: {await tgindex.count()}")

    asyncio.create_task(job())


@router.message(Command("watchlist"))
async def cmd_watchlist(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await db.q("SELECT w.username, w.title, w.status, (SELECT COUNT(*) FROM tg_index i WHERE i.username=w.username) n FROM tg_watch w ORDER BY w.added_ts DESC LIMIT 40")
    total = await db.q1("SELECT COUNT(*) c FROM tg_index")
    if not rows:
        return await m.answer("База каналов пустая. Добавь каналы: <code>/watch @канал1 @канал2</code> или жди автопоиска (раз в 12 часов).")
    ico = {"ok": "✅", "error": "❌", "skip": "➖"}
    from . import tgindex, userbot
    q = await tgindex.quota(userbot.CLIENT) if userbot.CLIENT else ""
    await m.answer(f"Постов в базе: {total['c']}\nПоиск по всем постам Telegram: {q}\n" + "\n".join(f"{ico.get(r['status'], '•')} @{r['username']} · {r['n']} постов" for r in rows))


@router.message(Command("unwatch"))
async def cmd_unwatch(m: Message, command: CommandObject):
    if not is_admin(m.from_user.id):
        return
    from . import tgindex
    u = tgindex.norm(command.args or "")
    if not u:
        return await m.answer("Формат: <code>/unwatch @канал</code>")
    await db.run("DELETE FROM tg_watch WHERE username=?", (u,))
    await db.run("DELETE FROM tg_index WHERE username=?", (u,))
    await tgindex.load_watched()
    await m.answer(f"Убрала @{e(u)} из базы.")


@router.message(Command("discover"))
async def cmd_discover(m: Message, command: CommandObject):
    """/discover [число] [слова] — найти и добавить публичные каналы (от 1000 подписчиков). Например: /discover 30 антискам"""
    if not is_admin(m.from_user.id):
        return
    from . import tgindex, userbot
    if not userbot.CLIENT:
        return await m.answer("Нет входа Telethon.")
    parts = (command.args or "").split()
    n = 5
    if parts and parts[0].isdigit():
        n = max(1, min(40, int(parts.pop(0))))
    kws = [" ".join(parts)] if parts else None
    await m.answer(f"Ищу каналы ({'по запросу «' + kws[0] + '»' if kws else 'по ключевым словам про скам и заработок'}), добавлю до {n}. Это займёт несколько минут, напишу, когда закончу.")

    async def job():
        added = await tgindex.discover(userbot.CLIENT, max_new=n, keywords=kws)
        await m.answer((f"Добавила {len(added)}: " + ", ".join("@" + e(a) for a in added)) if added else "Новых подходящих каналов не нашла.") 
        await m.answer(f"Каналов в базе: {await tgindex.count()}")

    asyncio.create_task(job())


@router.message(Command("digest"))
async def cmd_digest(m: Message, command: CommandObject):
    """/digest — показать Топ-5 тебе; /digest send — опубликовать в DIGEST_CHAT."""
    if not is_admin(m.from_user.id):
        return
    if (command.args or "").strip() == "send":
        if not config.DIGEST_CHAT:
            return await m.answer("Канал не задан: добавь DIGEST_CHAT в .env.")
        try:
            r = await jobs.send_digest(bot)
        except Exception as ex:
            return await m.answer(f"Не вышло опубликовать: {e(ex)}. Бот должен быть админом канала.")
        return await m.answer("Опубликовано." if r == "channel" else "Пока нет проектов для подборки.")
    text = await jobs.top5_text(config.BOT_USERNAME)
    await m.answer(text or "Пока нет проектов для подборки.", disable_web_page_preview=True)


@router.message(Command("sales"))
async def cmd_sales(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await db.q("SELECT kind, COUNT(*) n, SUM(stars) s FROM payments WHERE status='paid' GROUP BY kind")
    refunded = await db.q1("SELECT COALESCE(SUM(stars),0) s FROM payments WHERE status='refunded'")
    if not rows:
        return await m.answer("Продаж пока нет.")
    lines = [f"{config.PRODUCT_NAMES.get(r['kind'], r['kind'])}: {r['n']} шт · {r['s']}⭐" for r in rows]
    total = sum(r["s"] for r in rows)
    await m.answer("💰 <b>Продажи</b>\n" + "\n".join(lines) + f"\n\nИтого: <b>{total}⭐</b> (возвраты: {refunded['s']}⭐)")


# ───────────── автоимпорт: источники и реф-ссылки ─────────────
REF_NOTE = {
    "applied": "💸 твоя реф-ссылка подставлена",
    "auto": "🤖 в ссылке стоит твой Telegram-айди (по шаблону бота). Открой ссылку и проверь, что она рабочая, прежде чем одобрять",
    "missing": "❓ в посте есть реф-ссылка, пока я её убрал. Ответь на вопрос ниже: твоя она или нет",
    "none": "ссылка без реф-параметров",
}


async def notify_admins_ingested(res: dict) -> None:
    if not bot or res.get("status") != "created":
        return
    p = await db.q1("SELECT * FROM projects WHERE id=?", (res["pid"],))
    text = moderation_card(p, None) + f"\n\n{REF_NOTE[res['ref']]}\n📥 {e(res.get('source', ''))}"
    for admin in config.ADMIN_IDS:
        try:
            await bot.send_message(admin, text, reply_markup=moderation_kb(p["id"]), disable_web_page_preview=True)
            if res["ref"] == "missing" and p["ref_orig"]:
                await bot.send_message(
                    admin,
                    f"🔗 <b>{e(p['name'])}</b>: в посте реф-ссылка\n<code>{e(p['ref_orig'])}</code>\n\nЭто твоя ссылка?",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="✅ Да, моя", callback_data=f"rf:y:{p['id']}")],
                        [InlineKeyboardButton(text="✏️ Нет, пришлю свою", callback_data=f"rf:n:{p['id']}")],
                        [InlineKeyboardButton(text="🚫 Без реф-ссылки", callback_data=f"rf:x:{p['id']}")],
                    ]), disable_web_page_preview=True)
        except Exception:
            log.exception("ingest notify")


WAIT_REF: dict[int, int] = {}  # admin_id -> project_id, чью ссылку ждём


@router.callback_query(F.data.startswith("rf:"))
async def cb_ref_question(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("Нет доступа", show_alert=True)
    _, action, raw = c.data.split(":")
    p = await db.q1("SELECT * FROM projects WHERE id=?", (int(raw),))
    if not p:
        return await c.answer("Проект не найден", show_alert=True)
    if not p["ref_orig"]:
        return await c.answer("Уже обработано", show_alert=True)
    if action == "y":
        key, n = await ingest.set_ref_rule(p["ref_orig"])
        await db.run("UPDATE projects SET ref_orig='' WHERE id=?", (p["id"],))
        note = f"✅ Запомнила как твою для <b>{e(key)}</b>. Теперь она подставляется во все проекты этого сайта (обновлено: {n})."
    elif action == "n":
        WAIT_REF[c.from_user.id] = p["id"]
        note = f"✏️ Жду твою ссылку для <b>{e(p['name'])}</b>. Просто пришли её следующим сообщением (отмена: /cancel)."
    else:
        await db.run("UPDATE projects SET ref_orig='' WHERE id=?", (p["id"],))
        note = "🚫 Оставила ссылку без реф-параметров."
    try:
        await c.message.edit_text(note, reply_markup=None)
    except TelegramBadRequest:
        pass
    await c.answer()


async def do_check(m: Message, raw: str) -> None:
    """SCAM CHECK из чата: ссылка из команды, текста или пересланного поста."""
    uid = m.from_user.id
    row = await db.q1("SELECT pro_until FROM users WHERE id=?", (uid,))
    pro = bool(row and row["pro_until"] > time.time())
    note = await m.answer("🛡 Проверяю: домен, сайт, отзывы в сети. Это займёт до минуты…")
    try:
        r = await check.run(raw, uid, is_admin(uid), pro)
    except check.CheckError as ex:
        await note.edit_text(str(ex))
        return
    except Exception:
        log.exception("check failed")
        await note.edit_text("Не получилось проверить, попробуй позже.")
        return
    await note.edit_text(check.to_text(r), disable_web_page_preview=True,
                         reply_markup=open_kb(r.get("catalog_id"), "🚀 Открыть в каталоге") if r.get("catalog_id") else open_kb())


@router.message(Command("check"))
async def cmd_check(m: Message, command: CommandObject):
    if m.chat.type != "private":
        return
    raw = (command.args or "").strip()
    if not raw:
        return await m.answer("Пришли ссылку после команды: <code>/check example.com</code>\nИли просто перешли мне пост с проектом.")
    await do_check(m, raw)


@router.message(Command("cancel"))
async def cmd_cancel(m: Message):
    if is_admin(m.from_user.id) and WAIT_REF.pop(m.from_user.id, None):
        await m.answer("Ок, отменено.")


def msg_urls(m: Message) -> list[str]:
    """Все ссылки поста: в тексте, под словами (text_link), в упоминаниях @бот и в кнопках под постом."""
    text = m.text or m.caption or ""
    out = []
    for en in (m.entities or []) + (m.caption_entities or []):
        if en.type == "text_link" and en.url:
            out.append(en.url)
        elif en.type == "url":
            out.append(en.extract_from(text))
        elif en.type == "mention":
            out.append("https://t.me/" + en.extract_from(text).lstrip("@"))
    rm = getattr(m, "reply_markup", None)
    for row in (rm.inline_keyboard if rm else []):
        for b in row:
            if b.url:
                out.append(b.url)
            elif b.web_app:
                out.append(b.web_app.url)
    out = [u for u in out if u and not u.startswith("tg://")]
    return list(dict.fromkeys(out + ingest.extract_urls(text)))


async def _own_channel(chat_id: int) -> bool:
    """Свой канал — тот, где админ каталога тоже администратор. Бота в канал может добавить кто угодно."""
    try:
        admins = await bot.get_chat_administrators(chat_id)
    except Exception:
        log.warning("cannot read admins of channel %s", chat_id, exc_info=True)
        return False
    return any(a.user.id in config.ADMIN_IDS for a in admins)


@router.channel_post(F.text | F.caption)
async def on_channel_post(m: Message):
    """Бот — админ в твоём канале: каждый новый пост разбирается автоматически."""
    if not await _own_channel(m.chat.id):
        return
    res = await ingest.ingest(m.text or m.caption or "", msg_urls(m), f"канал «{m.chat.title}»")
    await notify_admins_ingested(res)


@router.message(Command("ref"))
async def cmd_ref(m: Message, command: CommandObject):
    """/ref <твоя реф-ссылка> — запомнить; дальше она подставляется во все проекты этого сайта"""
    if not is_admin(m.from_user.id):
        return
    link = (command.args or "").strip()
    if not link or "." not in link:
        return await m.answer("Формат: <code>/ref https://сайт.com/?r=твойкод</code>\nСсылка запомнится для этого сайта и подставится автоматически.")
    key, n = await ingest.set_ref_rule(link)
    await m.answer(f"✅ Реф-ссылка для <b>{e(key)}</b> сохранена. Обновлено проектов в базе: {n}.", disable_web_page_preview=True)


@router.message(Command("import"))
async def cmd_import(m: Message):
    """/import — отправить стартовые проекты из канала на одобрение"""
    if not is_admin(m.from_user.id):
        return
    new = await starter.run(m.from_user.id)
    if not new:
        return await m.answer("Все проекты из набора уже есть. Очередь: /pending")
    await m.answer(f"Добавила на одобрение: {len(new)}. Проверь каждую карточку или нажми /approveall.")
    for pid in new:
        p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
        await m.answer(moderation_card(p, None), reply_markup=moderation_kb(pid), disable_web_page_preview=True)
        await asyncio.sleep(0.05)


@router.message(Command("cleanrefs"))
async def cmd_cleanrefs(m: Message, command: CommandObject):
    """/cleanrefs — показать чужие реф-коды в старых проектах; /cleanrefs go — убрать"""
    if not is_admin(m.from_user.id):
        return
    apply = (command.args or "").strip().lower() == "go"
    changes = await ingest.clean_refs(apply)
    if not changes:
        return await m.answer("Чужих реф-кодов в проектах нет.")
    blocks = [f"#{pid}\nбыло: <code>{e(old)}</code>\nстало: <code>{e(new)}</code>" for pid, _, old, new in changes]
    head = f"✅ Исправила ссылок: {len(changes)}" if apply else f"Нашла ссылок: {len(changes)}. Пока ничего не меняла."
    text = head
    for block in blocks:  # длинный список режем на несколько сообщений
        if len(text) + len(block) > 3500:
            await m.answer(text, disable_web_page_preview=True)
            text = ""
        text += "\n\n" + block
    if not apply:
        text += "\n\nЕсли среди них есть твои ссылки, сначала сохрани их через /ref. Убрать чужие: <code>/cleanrefs go</code>"
    await m.answer(text, disable_web_page_preview=True)


@router.message(Command("refs"))
async def cmd_refs(m: Message):
    if not is_admin(m.from_user.id):
        return
    rows = await db.q("SELECT key, link FROM ref_rules ORDER BY key")
    await m.answer("\n".join(f"• <b>{e(r['key'])}</b> → {e(r['link'])}" for r in rows) or "Реф-ссылок пока нет. Добавь: <code>/ref ссылка</code>",
                   disable_web_page_preview=True)


@router.message(Command("unref"))
async def cmd_unref(m: Message, command: CommandObject):
    if not is_admin(m.from_user.id) or not (command.args or "").strip():
        return
    await db.run("DELETE FROM ref_rules WHERE key=?", (command.args.strip().lower(),))
    await m.answer("Удалено. В уже добавленных проектах ссылки остались как есть.")


@router.message(Command("approveall"))
async def cmd_approveall(m: Message):
    """Опубликовать всю очередь одним нажатием."""
    if not is_admin(m.from_user.id):
        return
    rows = await db.q("SELECT id FROM projects WHERE status='pending' AND id NOT IN (SELECT project_id FROM notion_review)")
    for r in rows:
        await approve_project(r["id"])
    await m.answer(f"✅ Опубликовано: {len(rows)}")


@router.message(Command("admin"))
async def cmd_admin(m: Message):
    if not is_admin(m.from_user.id):
        return
    await m.answer(
        "<b>Как добавлять проекты</b>\nПерешли мне пост или пришли текст со ссылкой, всё остальное сделаю сам.\n\n"
        "/ref ссылка — твоя реф-ссылка для сайта\n/refs — список реф-ссылок\n/unref сайт — удалить\n"
        "/check ссылка — проверка на скам · /pending — очередь\n/approveall — опубликовать всё из очереди\n/dash — сводка · /stats · /sales\n/analyze id — прочитать сайт проекта ИИ · /web id — отзывы из сети · /backup — бэкап базы · /digest — Топ-5 (/digest send — в канал)\n"
        "/import — стартовые проекты из канала\n"
        "/cleanrefs — чужие реф-коды в старых проектах\n"
        "/supportchat — отправь в закрытой группе поддержки для подключения предложений\n"
        "Халява: /dealwatch — каналы · /deals — обновить · /deal — добавить вручную\n"
        "/feature id дней · /verify id · /pro user_id дней · /owner id user_id · /add · /ban")


# ───────────── халява ─────────────
def deal_card(d: dict) -> str:
    lines = [f"🎁 <b>{e(d['title'])}</b>", f"{deals.SECTIONS[d['section']]}" + (f" · {e(d['brand'])}" if d["brand"] else "")]
    if d["how"]:
        lines.append(e(d["how"]))
    if d["code"]:
        lines.append(f"Код: <code>{e(d['code'])}</code>")
    if d["until_ts"]:
        lines.append("До " + time.strftime("%d.%m.%Y", time.gmtime(d["until_ts"])))
    lines.append(f"Ссылка: {e(d['url'])}" if d["url"] else "Ссылки нет")
    if d.get("blocked"):
        lines.append("⚠️ <b>Ссылка есть в списках фишинга!</b>")
    if d["src"]:
        lines.append(f'<a href="{e(d["src"])}">Исходный пост</a>')
    return "\n".join(lines)


async def send_list(m: Message, uid: int, query: str) -> None:
    """Список халявы по запросу. Готовый ответ из кэша лимит не тратит."""
    items = await deals.cached_answer(query)
    note = None
    if items is None:
        now = int(time.time())
        used = (await db.q1("SELECT COUNT(*) n FROM deal_asks WHERE user_id=? AND ts>?", (uid, now - 86400)))["n"]
        if not is_admin(uid) and used >= config.DEALS_ASK_PER_DAY:
            await m.answer("На сегодня поиски закончились, приходи завтра.")
            return
        slot = await db.run("INSERT INTO deal_asks(user_id, ts) VALUES(?,?)", (uid, now))
        note = await m.answer("🔎 Ищу, это до минуты…")
        try:
            items = await asyncio.wait_for(deals.find_list(query), 100)
        except Exception:
            log.exception("deal list")
            items = []
        if not items:
            await db.run("DELETE FROM deal_asks WHERE rowid=?", (slot,))
    if items:
        parts = [f"{i}. <a href=\"{e(d['url'])}\">{e(d['title'])}</a>" + (f"\n{e(d['how'])}" if d["how"] else "") for i, d in enumerate(items, 1)]
        text = "🎁 <b>Вот что нашла:</b>\n\n" + "\n\n".join(parts) + "\n\n<i>Это результаты поиска, я их не проверяла вручную. Не вводи пароли и сид-фразы ради «подарков».</i>"
    else:
        text = "Ничего не нашла. Попробуй спросить по-другому или позже."
    if note:
        await note.edit_text(text, disable_web_page_preview=True, reply_markup=halyava_kb())
    else:
        await m.answer(text, disable_web_page_preview=True, reply_markup=halyava_kb())


def _asks_deals(m: Message) -> bool:
    """Короткая своя просьба без ссылок. Пересланные посты админа идут в разбор проектов, как раньше."""
    text = m.text or ""
    return (m.chat.type == "private" and not m.forward_origin and len(text) <= 120 and not text.startswith("/")
            and not ingest.extract_urls(text) and bool(deals.ASK_RE.search(text)))


@router.message(F.text, _asks_deals)
async def on_deal_question(m: Message):
    await send_list(m, m.from_user.id, m.text)


def halyava_kb(section: str | None = None, uid: int = 0) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=name, callback_data=f"hal:{key}")] for key, name in deals.SECTIONS.items()]
    if section and is_admin(uid):
        rows.insert(0, [InlineKeyboardButton(text="🔄 Обновить", callback_data=f"hal:refresh:{section}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def halyava_text(section: str) -> str:
    parts = [f"<b>{deals.SECTIONS[section]}</b>"]
    for d in await deals.listing(section):
        lines = [f"🎁 <b>{e(d['title'])}</b>" + (f" · {e(d['brand'])}" if d["brand"] else "")]
        if d["how"]:
            lines.append(e(d["how"]))
        if d["code"]:
            lines.append(f"Код: <code>{e(d['code'])}</code>")
        if d["until_ts"]:
            lines.append("До " + time.strftime("%d.%m", time.gmtime(d["until_ts"])))
        if d["url"]:
            lines.append(f'<a href="{e(d["url"])}">Забрать</a>')
        block = "\n".join(lines)
        if len("\n\n".join(parts + [block])) > 3800:  # предел сообщения Telegram
            break
        parts.append(block)
    if len(parts) == 1:
        parts.append("Пока пусто.")
    else:
        parts.append("<i>Найдено автоматически. Условия проверяй на сайте того, кто даёт бонус.</i>")
    return "\n\n".join(parts)


async def show_section(m: Message, section: str, uid: int) -> None:
    await m.answer(await halyava_text(section), reply_markup=halyava_kb(section, uid), disable_web_page_preview=True)


@router.message(Command("halyava"))
async def cmd_halyava(m: Message, command: CommandObject):
    if m.chat.type != "private":
        return
    if (command.args or "").strip():
        return await send_list(m, m.from_user.id, command.args.strip()[:120])
    await m.answer("🎁 <b>Халява</b>: выбери раздел.", reply_markup=halyava_kb())


@router.callback_query(F.data.startswith("hal:"))
async def cb_halyava(c: CallbackQuery):
    parts = c.data.split(":")
    section = parts[-1]
    if section not in deals.SECTIONS:
        await c.answer()
        return await c.message.answer("🎁 <b>Халява</b>: выбери раздел.", reply_markup=halyava_kb())
    if parts[1] != "refresh":
        await c.answer()
        return await show_section(c.message, section, c.from_user.id)
    if not is_admin(c.from_user.id):
        return await c.answer("Обновляет только админ", show_alert=True)
    await c.answer("Ищу, это пара минут")

    async def job():
        try:
            new = await deals.find(section)
            why = "" if deals.ai_enabled() else " Для поиска нужен ключ нейросети в .env."
            await c.message.answer(f"Добавила новых: {len(new)}." if new else "Нового не нашла." + why)
            await show_section(c.message, section, c.from_user.id)
            await notify_admins_deals(new)
        except Exception:
            log.exception("deals refresh")
            await c.message.answer("Не получилось обновить, попробуй позже.")

    asyncio.create_task(job())


async def notify_admins_deals(ids: list[int]) -> None:
    if not bot:
        return
    for did in ids:
        d = await deals.card(did)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🗑 Убрать из раздела", callback_data=f"deal:rj:{did}")]])
        for admin in config.ADMIN_IDS:
            try:
                await bot.send_message(admin, deal_card(d), reply_markup=kb, disable_web_page_preview=True)
            except Exception:
                log.exception("cannot notify admin %s", admin)
            await asyncio.sleep(0.05)


@router.callback_query(F.data.startswith("deal:"))
async def cb_deal(c: CallbackQuery):
    if not is_admin(c.from_user.id):
        return await c.answer("Нет доступа", show_alert=True)
    _, action, raw = c.data.split(":")
    status, verdict = ("approved", "✅ Опубликовано") if action == "ap" else ("rejected", "🗑 Убрано")
    await db.run("UPDATE deals SET status=? WHERE id=?", (status, int(raw)))
    await c.message.edit_text(f"{c.message.html_text}\n\n<b>{verdict}</b>", reply_markup=None, disable_web_page_preview=True)
    await c.answer(verdict)


@router.message(Command("dealwatch"))
async def cmd_dealwatch(m: Message, command: CommandObject):
    """/dealwatch vibe|ua @канал … — брать халяву из этих каналов"""
    if not is_admin(m.from_user.id):
        return
    from . import tgindex, userbot
    args = (command.args or "").replace(",", " ").split()
    if len(args) < 2 or args[0] not in deals.SECTIONS:
        rows = await db.q("SELECT username, section FROM deal_channels ORDER BY section, username")
        have = "\n".join(f"{deals.SECTIONS[r['section']]}: @{e(r['username'])}" for r in rows) or "пока ни одного"
        return await m.answer("Формат: <code>/dealwatch vibe @канал1 @канал2</code> или <code>/dealwatch ua @канал</code>\n\nСейчас:\n" + have)
    if not userbot.CLIENT:
        return await m.answer("Нет входа Telethon, читать каналы нечем. Добавить вручную можно командой /deal")
    await m.answer("Читаю каналы, это займёт немного времени…")

    async def job():
        lines = []
        for r, ok, msg in await tgindex.add_many(userbot.CLIENT, args[1:20]):
            if ok:
                await deals.add_channel(tgindex.norm(r), args[0])
            lines.append(f"{'✅' if ok else '❌'} {e(r)}: {e(msg)}")
        new = await deals.collect()
        await m.answer("\n".join(lines) + f"\n\nДобавила предложений: {len(new)}")
        await notify_admins_deals(new)

    asyncio.create_task(job())


@router.message(Command("deals"))
async def cmd_deals(m: Message):
    """/deals — поискать новые предложения сейчас"""
    if not is_admin(m.from_user.id):
        return
    await m.answer("Ищу в интернете и в каналах, это пара минут…")

    async def job():
        new = await deals.find()
        why = "" if deals.ai_enabled() else " Для поиска в интернете нужен ключ нейросети в .env."
        await m.answer(f"Добавила новых: {len(new)}." if new else "Нового не нашла." + why)
        await notify_admins_deals(new)

    asyncio.create_task(job())


@router.message(Command("deal"))
async def cmd_deal(m: Message, command: CommandObject):
    """/deal vibe|ua | что дают | https://ссылка | условия"""
    if not is_admin(m.from_user.id):
        return
    parts = [x.strip() for x in (command.args or "").split("|")]
    if len(parts) < 2 or parts[0] not in deals.SECTIONS:
        return await m.answer("Формат:\n<code>/deal ua | Скидка 20% на всё | https://сайт | условия</code>\nРазделы: vibe, ua")
    url = await deals.clean_url(parts[2]) if len(parts) > 2 else ""
    did = await deals.add(parts[0], parts[1], url=url, how=parts[3] if len(parts) > 3 else "", status="approved")
    await m.answer("✅ Опубликовано" if did else "Не добавила: слишком коротко или такое уже есть")


# ───────────── скриншоты проектов ─────────────
SHOT_DIR = os.path.join(os.path.dirname(config.DB_PATH) or ".", "shots")
LAST_PROJECT: dict[int, tuple[int, float]] = {}   # админ → (проект, когда)
GROUPS: dict[str, "asyncio.Future"] = {}           # альбом → проект (подписи нет у всех фото сразу)


def _group(mgid: str):
    return GROUPS.setdefault(mgid, asyncio.get_event_loop().create_future())


async def attach_photo(m: Message, pid: int) -> str:
    """Сохраняет самое большое фото сообщения как скриншот проекта. → текст ответа."""
    n = (await db.q1("SELECT COUNT(*) n FROM project_shots WHERE project_id=?", (pid,)))["n"]
    p = await db.q1("SELECT name FROM projects WHERE id=?", (pid,))
    if not p:
        return ""
    if n >= config.MAX_SHOTS:
        return f"У «{p['name']}» уже {n} скринов, это максимум."
    os.makedirs(SHOT_DIR, exist_ok=True)
    sid = await db.run("INSERT INTO project_shots(project_id, file, created_at) VALUES(?,?,?)", (pid, "", int(time.time())))
    fname = f"{sid}.jpg"
    try:
        await bot.download(m.photo[-1], destination=os.path.join(SHOT_DIR, fname))
    except Exception:
        log.exception("download shot")
        await db.run("DELETE FROM project_shots WHERE id=?", (sid,))
        return "Не получилось скачать фото, пришли ещё раз."
    await db.run("UPDATE project_shots SET file=? WHERE id=?", (fname, sid))
    return f"📷 Скрин {n + 1}/{config.MAX_SHOTS} добавлен к «{p['name']}»"


def _remember(uid: int, pid: int, mgid: str | None) -> None:
    LAST_PROJECT[uid] = (pid, time.time())
    if mgid:
        fut = _group(mgid)
        if not fut.done():
            fut.set_result(pid)


FACT_FIELDS = {"вывод": "min_out", "вложения": "invest", "сложность": "difficulty", "скорость": "pay_speed", "чек": "checked", "страна": "geo"}
GEO_MAP = {"украина": "ua", "мир": "world", "все": "world", "нет": ""}
INVEST_MAP = {"нет": "none", "без": "none", "немного": "small", "мало": "small", "нужны": "required", "да": "required"}
DIFF_MAP = {"низкая": "low", "легко": "low", "средняя": "mid", "высокая": "high", "сложно": "high"}


@router.message(Command("fact"))
async def cmd_fact(m: Message, command: CommandObject):
    """/fact id вывод $0.10 · вложения нет|немного|нужны · сложность низкая|средняя|высокая · скорость мгновенно · чек Регистрация работает"""
    if not is_admin(m.from_user.id):
        return
    a = (command.args or "").split(None, 2)
    help_ = ("Формат: <code>/fact 12 вывод $0.10</code>\n<code>/fact 12 вложения нет</code> (нет / немного / нужны)\n<code>/fact 12 сложность низкая</code> (низкая / средняя / высокая)\n"
             "<code>/fact 12 страна украина</code> (украина / мир / нет)\n<code>/fact 12 скорость мгновенно</code>\n<code>/fact 12 чек Регистрация работает</code>: строка в «Что проверено» (добавляется)\n"
             "<code>/fact 12 чек очистить</code> · <code>/fact 12</code>: показать паспорт")
    if not a or not a[0].isdigit():
        return await m.answer(help_)
    pid = int(a[0])
    p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
    if not p:
        return await m.answer("Нет такого проекта.")
    if len(a) < 3:
        return await m.answer(f"<b>{e(p['name'])}</b>\nвывод: {e(p['min_out'] or '—')}\nвложения: {e(p['invest'] or '—')}\nсложность: {e(p['difficulty'] or '—')}\n"
                              f"скорость: {e(p['pay_speed'] or '—')}\nпроверено:\n{e(p['checked'] or '—')}\n\n" + help_)
    field = FACT_FIELDS.get(a[1].lower())
    val = a[2].strip()
    if not field:
        return await m.answer(help_)
    if field == "invest":
        val = INVEST_MAP.get(val.lower())
    elif field == "difficulty":
        val = DIFF_MAP.get(val.lower())
    elif field == "geo":
        val = GEO_MAP.get(val.lower())
    elif field == "checked":
        if val.lower() in ("очистить", "clear"):
            val = ""
        else:
            val = (p["checked"] + "\n" if p["checked"] else "") + val[:120]
            val = "\n".join(val.splitlines()[-10:])
    else:
        val = val[:30]
    if val is None:
        return await m.answer(help_)
    await db.run(f"UPDATE projects SET {field}=?, checked_at=? WHERE id=?", (val, int(time.time()), pid))
    await m.answer("✅ Готово. Паспорт проекта обновлён.")


@router.message(Command("shots"))
async def cmd_shots(m: Message, command: CommandObject):
    """/shots <id> — следующие присланные фото станут скринами этого проекта; /shots <id> clear — удалить все"""
    if not is_admin(m.from_user.id):
        return
    a = (command.args or "").split()
    if not a or not a[0].isdigit():
        return await m.answer("Формат: <code>/shots 12</code>, потом присылай фото. Удалить все скрины: <code>/shots 12 clear</code>")
    pid = int(a[0])
    p = await db.q1("SELECT name FROM projects WHERE id=?", (pid,))
    if not p:
        return await m.answer("Нет такого проекта.")
    if len(a) > 1 and a[1] == "clear":
        await db.run("DELETE FROM project_shots WHERE project_id=?", (pid,))
        return await m.answer("Скрины удалены.")
    LAST_PROJECT[m.from_user.id] = (pid, time.time())
    n = (await db.q1("SELECT COUNT(*) n FROM project_shots WHERE project_id=?", (pid,)))["n"]
    await m.answer(f"Ок, «{e(p['name'])}» (скринов: {n}). Присылай фото, они добавятся к этому проекту.")


_notion_lock = asyncio.Lock()


def _notion_file(m: Message) -> bool:
    if not m.document or not m.from_user or not is_admin(m.from_user.id):
        return False
    name = (m.document.file_name or "").lower()
    return (m.caption or "").strip().lower() == "/importnotion" or name.startswith("exportblock-")


@router.message(Command("importnotion"), ~F.document)
async def cmd_importnotion(m: Message):
    if is_admin(m.from_user.id) and m.chat.type == "private":
        await m.answer("Пришли ZIP или CSV из Notion как документ с подписью /importnotion. "
                       "Проверю проекты, исправлю старые ссылки по таблице и добавлю подходящие в очередь модерации. "
                       "Платные API не используются; это не подтверждение выплат.")


@router.message(F.document, F.chat.type == "private", _notion_file)
async def on_notion_file(m: Message):
    from collections import Counter
    import io

    if _notion_lock.locked():
        return await m.answer("Импорт уже идёт. Дождись отчёта.")
    if (m.document.file_size or 0) > notion_import.MAX_FILE:
        return await m.answer("Файл больше 2 МБ. Экспортируй только таблицу проектов.")
    async with _notion_lock:
        try:
            dest = io.BytesIO()
            await m.bot.download(m.document, destination=dest)
            rows = notion_import.parse_export(dest.getvalue())
        except ValueError as exc:
            return await m.answer(e(exc))
        except Exception:
            log.exception("Notion file download")
            return await m.answer("Не смогла прочитать файл. Попробуй отправить CSV.")
        note = await m.answer(f"Получила {len(rows)} строк. Проверка может занять несколько минут; можешь продолжать пользоваться ботом.")
        async def progress(done, total):
            try:
                await note.edit_text(f"Проверяю Notion: {done} из {total}.")
            except Exception:
                pass
        try:
            results = await notion_import.run(rows, m.from_user.id, progress)
        except Exception:
            log.exception("Notion audit failed")
            return await m.answer("Проверка прервалась. Отправь тот же файл снова: уже созданные карточки не дублируются.")
        n = Counter(r["state"] for r in results)
        await m.answer_document(BufferedInputFile(notion_import.report_csv(results), filename="radar-notion-report.csv"),
            caption=(f"Готово: {len(rows)} строк. На утверждении Notion: {n['pending']+n['pending_existing']}; ручная проверка: {n['manual_pending']} "
                     f"(новых {n['pending']}); опубликованы ранее: {n['approved']}; дублей в файле: {n['duplicate']}; "
                     f"карточек с исправленными ссылками: {sum(r.get('ref_fixed',0) for r in results)}. "
                     f"Активность неясна: {n['uncertain']}; риск: {n['risk']}; ранее отклонено: {n['rejected']}; "
                     f"ошибки: {n['invalid']}. "
                     "Не публиковала автоматически. /pendingnotion — все; /pendingnotion cards — банки и криптокарты; /pendingnotion uncertain — ручная проверка."))
        try:
            await note.edit_text("Проверка завершена. Отчёт ниже.")
        except Exception:
            pass
        if n["pending"] + n["pending_existing"] + n["manual_pending"]:
            await cmd_pendingnotion(m)


@router.message((F.text | F.caption) & (F.chat.type == "private"))
async def on_admin_post(m: Message):
    """Админ переслал пост или прислал текст: разбираем и присылаем карточку на проверку."""
    if (m.text or "").startswith("/"):
        return
    text = m.text or m.caption or ""
    post = bool(m.forward_origin) or len(text) > 120  # похоже на рекламный пост, а не на вопрос
    if not is_admin(m.from_user.id):  # обычный человек: ссылка или пересланный пост → разбор и проверка на скам
        urls = msg_urls(m)
        found = lapsha.analyze(text, urls)
        if post or any(x["key"] != "ref" for x in found):
            await m.answer(lapsha.report(found), disable_web_page_preview=True)
            if not urls:
                return
        if urls:
            return await do_check(m, urls[0])
        return await m.answer("Пришли ссылку на сайт или бота, или перешли пост с проектом. Я проверю на скам.", reply_markup=open_kb())
    if m.from_user.id in WAIT_REF:
        urls = msg_urls(m)
        if len(urls) == 1 and len((m.text or "").strip()) < 400:
            pid = WAIT_REF.pop(m.from_user.id)
            link = services.normalize_url(urls[0])
            p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
            if p and ingest.rule_key(link) != ingest.rule_key(p["url"]):
                WAIT_REF[m.from_user.id] = pid
                return await m.answer("Эта ссылка с другого сайта, не как у проекта "
                                      f"(<code>{e(ingest.rule_key(p['url']))}</code>). Пришли ссылку именно для него или /cancel.")
            key, n = await ingest.set_ref_rule(link)
            await db.run("UPDATE projects SET ref_orig='' WHERE id=?", (pid,))
            return await m.answer(f"✅ Добавлено. Твоя ссылка для <b>{e(key)}</b> подставлена, обновлено проектов: {n}.")
        return await m.answer("Жду одну ссылку для проекта (или /cancel).")
    if post and (found := lapsha.analyze(text, msg_urls(m))):
        await m.answer(lapsha.report(found), disable_web_page_preview=True)
    await bot.send_chat_action(m.chat.id, "typing")
    res = await ingest.ingest(m.text or m.caption or "", msg_urls(m), "переслано тобой")
    if res["status"] in ("created", "duplicate"):
        pid = res.get("pid")
        if not pid and res["status"] == "duplicate":
            key = ingest.url_key(res["project"]["url"])
            for r in await db.q("SELECT id, url FROM projects WHERE status IN ('approved','pending','archived')"):
                if ingest.url_key(r["url"]) == key:
                    pid = r["id"]
        if pid:
            _remember(m.from_user.id, pid, m.media_group_id)
            if m.photo:
                note = await attach_photo(m, pid)
                if note:
                    await m.answer(note)
    if res["status"] == "created":
        await notify_admins_ingested(res)
    elif res["status"] == "duplicate":
        await m.answer("Такой проект уже есть в каталоге или в очереди.")
    else:
        await m.answer({
            "short": "Слишком короткий текст. Перешли пост целиком: нужно хотя бы пара слов про проект и ссылка.",
            "no_url": "В этом посте нет ссылки (ни в тексте, ни под словами, ни в кнопках). Пришли ссылку отдельным сообщением вместе с названием.",
        }.get(res.get("reason"), "Ссылку нашёл, но не похоже, что это проект для заработка (или не удалось разобрать пост). "
                                "Если это проект, пришли так: <code>Название — описание</code> и ссылку."))


@router.message(F.chat.type == "private", ~F.text, ~F.caption)
async def on_admin_nontext(m: Message):
    """Переслали картинку/файл без подписи: сказать, что делать, а не молчать."""
    if is_admin(m.from_user.id) and not m.from_user.is_bot and m.photo:
        pid = None
        if m.media_group_id:  # альбом: проект определяется по сообщению с подписью
            try:
                pid = await asyncio.wait_for(asyncio.shield(_group(m.media_group_id)), timeout=60)
            except asyncio.TimeoutError:
                pid = None
        if not pid:
            last = LAST_PROJECT.get(m.from_user.id)
            if last and time.time() - last[1] < 1800:
                pid = last[0]
        if pid:
            LAST_PROJECT[m.from_user.id] = (pid, time.time())
            note = await attach_photo(m, pid)
            if note and not m.media_group_id:
                await m.answer(note)
            return
        return await m.answer("К какому проекту это фото? Сначала <code>/shots id</code> (id в карточке) или перешли пост с подписью и ссылкой.")
    if is_admin(m.from_user.id) and not m.from_user.is_bot and (m.photo or m.video or m.document or m.animation):
        urls = msg_urls(m)
        await m.answer("У поста нет текста, разбирать нечего." + (f" Ссылки в кнопках: {len(urls)}. Пришли текст с названием." if urls else
                                                                    " Пришли пост с подписью или текстом и ссылкой."))


async def run_bot() -> None:
    if not bot:
        log.warning("BOT_TOKEN не задан — бот не запущен")
        return
    try:
        config.BOT_USERNAME = (await bot.get_me()).username or ""
    except Exception:
        log.exception("get_me")
    try:
        await bot.set_my_commands([BotCommand(command="start", description="Главное меню"),
                                   BotCommand(command="check", description="Проверить ссылку на скам"),
                                   BotCommand(command="sos", description="Попал на скам: что делать"),
                                   BotCommand(command="halyava", description="Бонусы и акции")])
    except Exception:
        log.exception("bot commands")
    try:
        if config.WEBAPP_URL:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Каталог", web_app=WebAppInfo(url=app_url()))
            )
    except Exception:
        log.exception("menu button")
    await dp.start_polling(bot, handle_signals=False)
