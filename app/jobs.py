"""Фоновые задачи: бэкапы базы, ежедневный отчёт, еженедельный дайджест Топ-5."""
import asyncio
import datetime as dt
import glob
import gzip
import html
import logging
import os
import shutil
import time

from . import blocklist, config, db, risk, services, siteinfo, webintel

log = logging.getLogger("jobs")
BACKUP_DIR = os.path.join(os.path.dirname(config.DB_PATH) or ".", "backups")
KEEP_BACKUPS = 7
TG_FILE_LIMIT = 45 * 1024 * 1024


def e(s) -> str:
    return html.escape(str(s or ""))


# ───────────── бэкап ─────────────
async def make_backup() -> str:
    """Консистентная копия базы (VACUUM INTO) + gzip. Возвращает путь к .gz."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = dt.datetime.utcnow().strftime("%Y%m%d-%H%M")
    raw = os.path.join(BACKUP_DIR, f"app-{stamp}.db")
    if os.path.exists(raw):
        os.remove(raw)
    await db._db.execute("VACUUM INTO ?", (raw,))
    gz = raw + ".gz"
    with open(raw, "rb") as src, gzip.open(gz, "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst)
    os.remove(raw)
    os.chmod(gz, 0o600)
    for old in sorted(glob.glob(os.path.join(BACKUP_DIR, "app-*.db.gz")))[:-KEEP_BACKUPS]:
        os.remove(old)
    return gz


# ───────────── статистика ─────────────
async def dashboard_text() -> str:
    now = int(time.time())
    day = now - 86400
    week = now - 7 * 86400
    today = dt.datetime.utcnow().strftime("%Y-%m-%d")
    wk_days = [(dt.datetime.utcnow() - dt.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
    s = await db.q1(
        """SELECT
          (SELECT COUNT(*) FROM users) users,
          (SELECT COUNT(*) FROM users WHERE created_at>:day) users_day,
          (SELECT COUNT(*) FROM users WHERE created_at>:week) users_week,
          (SELECT COUNT(*) FROM users WHERE pro_until>:now) pro,
          (SELECT COUNT(*) FROM projects WHERE status='approved' AND category NOT IN ('author','community')) proj,
          (SELECT COUNT(*) FROM projects WHERE status='approved' AND category NOT IN ('author','community') AND created_at>:day) proj_day,
          (SELECT COUNT(*) FROM projects WHERE status='approved' AND category NOT IN ('author','community') AND online=0) down,
          (SELECT COUNT(*) FROM projects WHERE status='pending') pend,
          (SELECT COUNT(*) FROM proofs WHERE status='pending') proofs_pend,
          (SELECT COUNT(*) FROM claims WHERE status='pending') claims_pend,
          (SELECT COUNT(*) FROM projects WHERE verify_requested=1 AND verified=0) verify_pend,
          (SELECT COUNT(*) FROM projects WHERE featured_until>:now) featured,
          (SELECT COUNT(*) FROM comments WHERE is_deleted=0 AND created_at>:day) comments_day""",
        {"now": now, "day": day, "week": week},
    )
    dau = (await db.q1("SELECT COUNT(DISTINCT user_id) n FROM hits WHERE day=?", (today,)))["n"]
    wau = (await db.q1(
        f"SELECT COUNT(DISTINCT user_id) n FROM hits WHERE day IN ({','.join('?' * 7)})", tuple(wk_days)))["n"]
    clicks = (await db.q1("SELECT COUNT(*) n FROM hits WHERE day=? AND kind='click'", (today,)))["n"]
    clicks_w = (await db.q1(
        f"SELECT COUNT(*) n FROM hits WHERE kind='click' AND day IN ({','.join('?' * 7)})", tuple(wk_days)))["n"]

    async def stars(since):
        r = await db.q1("SELECT COALESCE(SUM(stars),0) s FROM payments WHERE status='paid' AND ts>?", (since,))
        return r["s"]

    inc_d, inc_w, inc_m = await stars(day), await stars(week), await stars(now - 30 * 86400)
    sold = await db.q("SELECT kind, COUNT(*) n, SUM(stars) s FROM payments WHERE status='paid' AND ts>? GROUP BY kind",
                      (week,))
    sold_txt = ", ".join(f"{config.PRODUCT_NAMES.get(r['kind'], r['kind'])} ×{r['n']}" for r in sold) or "нет"
    top = await db.q(
        """SELECT p.name, COUNT(*) n FROM hits h JOIN projects p ON p.id=h.project_id
           WHERE h.kind='click' AND h.day IN (%s) GROUP BY p.id ORDER BY n DESC LIMIT 3""" % ",".join("?" * 7),
        tuple(wk_days))
    top_txt = "\n".join(f"  {i + 1}. {e(r['name'])} — {r['n']}" for i, r in enumerate(top)) or "  пока нет данных"
    queue = s["pend"] + s["proofs_pend"] + s["claims_pend"] + s["verify_pend"]
    return (
        "📊 <b>RADAR CONTROL</b>\n\n"
        f"👥 Пользователей: <b>{s['users']}</b> (+{s['users_day']} за сутки, +{s['users_week']} за неделю)\n"
        f"🔥 Активных: DAU {dau} · WAU {wau} (по просмотрам в приложении)\n"
        f"⭐ PRO сейчас: {s['pro']}\n\n"
        f"📚 Проектов: <b>{s['proj']}</b> (+{s['proj_day']} за сутки) · лежат: {s['down']} · в рекомендациях: {s['featured']}\n"
        f"💬 Комментариев за сутки: {s['comments_day']}\n"
        f"🖱 Переходов: сегодня {clicks}, за 7 дней {clicks_w}\n"
        f"Топ по переходам (7 дней):\n{top_txt}\n\n"
        f"💰 Доход в Stars: сутки <b>{inc_d}</b> · неделя <b>{inc_w}</b> · 30 дней <b>{inc_m}</b>\n"
        f"Продано за неделю: {sold_txt}\n\n"
        f"🛎 Очередь на проверку: <b>{queue}</b> "
        f"(проекты {s['pend']}, пруфы {s['proofs_pend']}, владение {s['claims_pend']}, значок {s['verify_pend']})"
    )


# ───────────── дайджест ─────────────
async def top5_text(bot_username: str = "") -> str | None:
    rows = await db.q(services.BASE + " WHERE p.status='approved' AND p.category NOT IN ('author','community') AND p.online IS NOT 0",
                      {"uid": 0, "since": int(time.time()) - 7 * 86400})
    items = [services.enrich(r, 0) for r in rows]
    items = [i for i in items if i["trust"] >= 45 and not i["flag"] and i["risk"]["level"] != "high"]
    if not items:
        return None
    items.sort(key=lambda i: (-i["trust"], -(i["up"] or 0)))
    top = items[:5]
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    lines = []
    for m, i in zip(medals, top):
        verified = " ✅" if i["verified"] else ""
        lines.append(f"{m} <b>{e(i['name'])}</b>{verified} — доверие {i['trust']}/100\n{e(i['short_desc'])}")
    link = f"https://t.me/{bot_username}" if bot_username else ""
    foot = f"\n\n👉 Все проекты с отзывами и пруфами: {link}" if link else ""
    return "📡 <b>Топ-5 проектов недели</b>\n\n" + "\n\n".join(lines) + foot


async def daily_report_text() -> str:
    return await dashboard_text()


# ───────────── планировщик ─────────────
def _seconds_until(hour_utc: int, minute: int = 0, weekday: int | None = None) -> float:
    now = dt.datetime.utcnow()
    nxt = now.replace(hour=hour_utc, minute=minute, second=0, microsecond=0)
    if nxt <= now:
        nxt += dt.timedelta(days=1)
    if weekday is not None:
        while nxt.weekday() != weekday:
            nxt += dt.timedelta(days=1)
    return (nxt - now).total_seconds()


async def refresh_indexed_promos():
    """Keep the promo catalogue current without ever generating candidate projects."""
    from . import radar, tgindex
    if config.RADAR and await tgindex.count():
        log.info("promo radar: %d codes", await radar.collect_promos())


async def run_scheduler(bot) -> None:
    """Один цикл на все задачи; ошибки одной не валят остальные."""
    from aiogram.types import BufferedInputFile

    async def backup_job():
        while True:
            await asyncio.sleep(_seconds_until(1, 30))  # 01:30 UTC ≈ 03:30 Киев
            try:
                path = await make_backup()
                size = os.path.getsize(path)
                log.info("backup %s %d bytes", path, size)
                if bot and config.OWNER_ID and size < TG_FILE_LIMIT:
                    with open(path, "rb") as f:
                        await bot.send_document(config.OWNER_ID, BufferedInputFile(f.read(), os.path.basename(path)),
                                                caption="💾 Ежедневный бэкап базы")
            except Exception:
                log.exception("backup failed")
                if bot and config.OWNER_ID:
                    try:
                        await bot.send_message(config.OWNER_ID, "⚠️ Не удалось сделать бэкап базы, смотри логи сервера.")
                    except Exception:
                        pass

    async def report_job():
        while True:
            await asyncio.sleep(_seconds_until(7, 0))  # 07:00 UTC ≈ 09:00 Киев
            try:
                if bot:
                    for admin in config.ADMIN_IDS:
                        await bot.send_message(admin, await daily_report_text())
            except Exception:
                log.exception("daily report failed")

    async def digest_job():
        while True:
            await asyncio.sleep(_seconds_until(9, 0, weekday=6))  # воскресенье 09:00 UTC
            try:
                await send_digest(bot)
            except Exception:
                log.exception("digest failed")

    async def intel_job():
        await asyncio.sleep(120)
        while True:
            try:
                n = await blocklist.refresh()
                if n > 0:
                    log.info("blocklist updated: %d domains", n)
                log.info("intel refreshed for %d projects", await risk.refresh_intel())
                log.info("site analysis done for %d projects", await siteinfo.refresh())
                log.info("web intel done for %d projects", await webintel.refresh())
            except Exception:
                log.exception("intel failed")
            await asyncio.sleep(6 * 3600)

    async def watch_job():
        """Раз в 3 часа: догоняем новые посты каналов из базы (без вступления), чистим старое; автопоиск каналов тоже здесь."""
        from . import tgindex, userbot
        await asyncio.sleep(300)
        while True:
            try:
                if userbot.CLIENT:
                    if config.WATCH_AUTO:
                        log.info("watch: added channels: %s", await tgindex.discover(userbot.CLIENT))
                    log.info("watch: new posts %d, in index %d", await tgindex.refresh_all(userbot.CLIENT), await tgindex.cleanup())
                await refresh_indexed_promos()
            except Exception:
                log.exception("watch job failed")
            await asyncio.sleep(3 * 3600)

    async def deals_job():
        """Раз в день ищем халяву и присылаем админам на одобрение."""
        if not config.DEALS_ENABLED:
            return
        from . import deals
        from .bot import notify_admins_deals
        while True:
            await asyncio.sleep(_seconds_until(6, 15))  # 06:15 UTC ≈ 08:15 Киев
            try:
                await notify_admins_deals(await deals.find())
            except Exception:
                log.exception("deals failed")

    await asyncio.gather(backup_job(), report_job(), digest_job(), intel_job(), watch_job(), deals_job())


async def send_digest(bot, to_admin_only: bool = False) -> str:
    """Публикует Топ-5 в DIGEST_CHAT (если задан), иначе присылает админам. Возвращает куда ушло."""
    text = await top5_text(config.BOT_USERNAME)
    if not text:
        return "empty"
    targets = [config.DIGEST_CHAT] if config.DIGEST_CHAT and not to_admin_only else list(config.ADMIN_IDS)
    for t in targets:
        await bot.send_message(t, text, disable_web_page_preview=True)
    return "channel" if config.DIGEST_CHAT and not to_admin_only else "admin"
