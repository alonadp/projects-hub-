import asyncio
import base64
import hashlib
import html
import json
import logging
import re
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from . import check, config, db, deals, identity, ingest, live_radar, match, risk, services, siteinfo, social, webintel, project_art
from .auth import current_user
from .bot import (approve_project, bot, notify_admins_claim, notify_admins_new_project,
                  notify_admins_proof, notify_users)

router = APIRouter(prefix="/api")


# ───────────── модели ─────────────
class EditorFacts(BaseModel):
    # Empty means use the previous automatic/source-backed value. Explicit author
    # notes never change community votes, proof counts, risk or verification.
    min_out: str = Field(default="", max_length=120)
    invest: str = Field(default="", pattern="^(|none|small|required|unknown)$")
    pay_speed: str = Field(default="", max_length=120)
    history: str = Field(default="", max_length=160)
    how: str = Field(default="", max_length=1500)
    countries: str = Field(default="", max_length=200)
    checked: str = Field(default="", max_length=1500)
    payouts: str = Field(default="", max_length=500)


def _editor_json(facts: EditorFacts, previous: str = "{}") -> str:
    try:
        old = EditorFacts.model_validate_json(previous or "{}").model_dump(exclude_unset=True)
    except ValueError:
        old = {}
    old.update(facts.model_dump(exclude_unset=True))
    return json.dumps({k: v.strip() for k, v in old.items() if v.strip()}, ensure_ascii=False)


class SubmitIn(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    category: str
    url: str = Field(min_length=3, max_length=300)
    tg_url: str = Field(default="", max_length=300)
    short_desc: str = Field(min_length=5, max_length=120)
    description: str = Field(default="", max_length=1500)
    editor_facts: EditorFacts | None = None


class VoteIn(BaseModel):
    value: int = Field(ge=-1, le=1)  # 1 / -1 / 0 (снять)


class VerdictIn(BaseModel):
    verdict: str | None = None  # paid | unpaid | scam | null


class FavIn(BaseModel):
    on: bool


class HitIn(BaseModel):
    kind: str  # view | click


class ClaimIn(BaseModel):
    note: str = Field(default="", max_length=300)


class ProofIn(BaseModel):
    image: str = Field(min_length=100, max_length=3_000_000)  # dataURL (jpeg/png)
    note: str = Field(default="", max_length=200)
    kind: str = Field(default="payout", pattern="^(payout|experience)$")


class PayIn(BaseModel):
    kind: str
    project_id: int | None = None


class RefIn(BaseModel):
    code: str = Field(max_length=20)


class EarnIn(BaseModel):
    amount: float = Field(gt=0, le=100000)   # сколько получил, в долларах
    days: int = Field(ge=1, le=365)          # за сколько дней


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    parent_id: int | None = None


async def _approved_project(pid: int) -> dict:
    p = await db.q1("SELECT id FROM projects WHERE id=? AND status='approved'", (pid,))
    if not p:
        raise HTTPException(404, "Проект не найден")
    return p


# ───────────── Живой радар: сигналы сообщества ─────────────
_signal_lock = asyncio.Lock()


class SignalIn(BaseModel):
    kind: str
    note: str = Field(min_length=10, max_length=300)


@router.get("/live-radar")
async def live_snapshot(user=Depends(current_user)):
    result = await live_radar.snapshot(user["id"])
    if user["is_admin"]:
        result["pending"] = await live_radar.pending()
    return result


@router.post("/projects/{pid}/live-watch")
async def live_watch(pid: int, body: FavIn, user=Depends(current_user)):
    await _approved_project(pid)
    if body.on:
        await db.run("INSERT OR IGNORE INTO live_watch(project_id,user_id) VALUES(?,?)", (pid,user["id"]))
    else:
        await db.run("DELETE FROM live_watch WHERE project_id=? AND user_id=?", (pid,user["id"]))
    return {"watching": body.on}


@router.post("/projects/{pid}/signals")
async def create_signal(pid: int, body: SignalIn, user=Depends(current_user)):
    await _approved_project(pid)
    note = body.note.strip()
    if body.kind not in live_radar.KINDS or len(note) < 10:
        raise HTTPException(400, "Выбери тип сигнала и опиши, что произошло")
    now = int(time.time())
    async with _signal_lock:
        if (await db.q1("SELECT COUNT(*) n FROM project_signals WHERE user_id=? AND created_at>?",
                         (user["id"], now-86400)))["n"] >= 5:
            raise HTTPException(429, "Не больше 5 сигналов в сутки")
        if await db.q1("""SELECT id FROM project_signals WHERE project_id=? AND user_id=? AND kind=? AND status='pending'""",
                       (pid, user["id"], body.kind)):
            raise HTTPException(409, "Сигнал уже на модерации")
        sid = await db.run("INSERT INTO project_signals(project_id,user_id,kind,note,created_at) VALUES(?,?,?,?,?)",
                           (pid,user["id"],body.kind,note,now))
    asyncio.create_task(notify_users(list(config.ADMIN_IDS), "📡 Новый сигнал на модерации в «Живом радаре».", pid))
    return {"id": sid, "status": "pending"}


@router.post("/signals/{sid}/{action}")
async def review_signal(sid: int, action: str, user=Depends(current_user)):
    if not user["is_admin"]:
        raise HTTPException(403, "Только администратор")
    if action not in ("approve","reject"):
        raise HTTPException(400, "Неизвестное действие")
    s = await db.q1("""SELECT s.*,p.name FROM project_signals s JOIN projects p ON p.id=s.project_id
        WHERE s.id=? AND p.status='approved'""", (sid,))
    if not s or s["status"] != "pending":
        raise HTTPException(404, "Сигнал уже обработан или не найден")
    status = "approved" if action == "approve" else "rejected"
    changed = await db.run_rc("UPDATE project_signals SET status=?,reviewed_at=? WHERE id=? AND status='pending'",
                              (status, int(time.time()), sid))
    if not changed:
        raise HTTPException(409, "Сигнал уже обработан")
    if status == "approved":
        followers = [uid for uid in await live_radar.followers(s["project_id"]) if uid != s["user_id"]]
        if followers:
            message = f"📡 Новый сигнал: <b>{html.escape(s['name'])}</b> · {live_radar.KINDS[s['kind']]}. Сообщение принято модератором; это не окончательный вердикт."
            asyncio.create_task(notify_users(followers, message, s["project_id"]))
    return {"status": status}


# ───────────── общее ─────────────
@router.get("/me")
async def me(user=Depends(current_user)):
    row = await db.q1("SELECT xp, pro_until, quiz FROM users WHERE id=?", (user["id"],))
    quiz = json.loads(row["quiz"]) if row["quiz"] else None
    return {
        "user": {**user, "pro": row["pro_until"] > time.time(), **social.level_info(row["xp"])},
        "quiz": quiz,  # None — ещё не проходил: приложение покажет вопросы
        "bot": config.BOT_USERNAME,
        "simple": config.SIMPLE_UI,
        "deals_enabled": config.DEALS_ENABLED,
        "categories": [{"key": k, "name": n, "emoji": em} for k, n, em in config.CATEGORIES],
        "support_ready": bool(bot and await db.q1("SELECT 1 FROM support_chat WHERE singleton=1")),
    }


class QuizIn(BaseModel):
    goal: str = ""
    invest: str = ""
    time: str = ""
    skip: bool = False


class CheckIn(BaseModel):
    url: str = Field(min_length=3, max_length=300)


@router.post("/check")
async def check_link(body: CheckIn, user=Depends(current_user)):
    """SCAM CHECK по любой ссылке (не только из каталога)."""
    pro = (await db.q1("SELECT pro_until FROM users WHERE id=?", (user["id"],)) or {}).get("pro_until", 0) > time.time()
    try:
        return await check.run(body.url, user["id"], bool(user["is_admin"]), pro)
    except check.CheckError as ex:
        raise HTTPException(ex.code, str(ex))


@router.post("/check/quick")
async def quick_check_link(body: CheckIn, user=Depends(current_user)):
    pro = (await db.q1("SELECT pro_until FROM users WHERE id=?", (user["id"],)) or {}).get("pro_until", 0) > time.time()
    try:
        return await check.run_quick(body.url, user["id"], bool(user["is_admin"]), pro)
    except check.CheckError as ex:
        raise HTTPException(ex.code, str(ex)) from ex


@router.get("/match")
async def my_match(user=Depends(current_user)):
    row = await db.q1("SELECT quiz FROM users WHERE id=?", (user["id"],))
    a = match.clean_answers(json.loads(row["quiz"])) if row and row["quiz"] else None
    if not a:
        return {"answers": None, "items": []}
    return {"answers": a, "items": match.rank(await services.list_projects(user["id"]), a)}


@router.post("/quiz")
async def save_quiz(body: QuizIn, user=Depends(current_user)):
    """Сохранить ответы и сразу вернуть подборку. skip — пользователь пропустил вопросы, больше не спрашиваем."""
    if body.skip:
        await db.run("UPDATE users SET quiz=? WHERE id=?", ('{"skipped":1}', user["id"]))
        return {"answers": None, "items": []}
    a = match.clean_answers(body.model_dump())
    if not a:
        raise HTTPException(400, "Ответь на все три вопроса")
    await db.run("UPDATE users SET quiz=? WHERE id=?", (match.dumps(a), user["id"]))
    return {"answers": a, "items": match.rank(await services.list_projects(user["id"]), a)}


@router.get("/projects")
async def projects(cat: str = "all", q: str = "", sort: str = "trust", user=Depends(current_user)):
    if cat in ("author","community"):
        raise HTTPException(400, "Авторские проекты в отдельном разделе")
    items = await services.list_projects(user["id"], cat=cat, q=q.strip()[:60], sort=sort)
    allp = items if (cat == "all" and not q.strip()) else await services.list_projects(user["id"])
    featured = [p for p in allp if p["featured"]]
    featured.sort(key=lambda p: -p["featured_until"])
    author = await services.list_projects(user["id"], cat="author", sort="new")
    # Public author cards carry no earning/trust metrics.
    chats = await services.list_projects(user["id"], cat="community", sort="new")
    def cards(rows):
        return [{k:p[k] for k in ("id","name","category","short_desc","url","tg_url","created_at")} for p in rows]
    return {"items": items, "total": len(items), "featured": featured[:10], "author_projects": cards(author), "community_chats": cards(chats)}


@router.get("/projects/{pid}/art")
async def project_image(pid: int):
    """Public artwork only for published catalogue records, never referral URLs."""
    p = await db.q1("SELECT url,tg_url FROM projects WHERE id=? AND status='approved'", (pid,))
    name = project_art.public_profile(p["url"], p["tg_url"]) if p else ""
    result = await project_art.artwork(name) if name else None
    if result is None:
        return Response(status_code=404, headers={"Cache-Control": "public, max-age=900"})
    data, media = result
    return Response(data, media_type=media, headers={
        "Cache-Control": "public, max-age=43200", "X-Content-Type-Options": "nosniff",
    })


@router.get("/projects/{pid}")
async def project(pid: int, user=Depends(current_user)):
    p = await services.get_project(pid, user["id"])
    if not p or (p["status"] == "archived" and not user["is_admin"]) or (p["status"] != "approved" and not (p["mine"] or user["is_admin"])):
        raise HTTPException(404, "Проект не найден")
    p["live_watching"] = bool(await db.q1("SELECT 1 x FROM live_watch WHERE project_id=? AND user_id=?", (pid,user["id"])))
    return p


@router.post("/projects")
async def submit(body: SubmitIn, user=Depends(current_user)):
    _admin(user)
    if body.category not in config.CATEGORY_KEYS and body.category not in ("author", "community"):
        raise HTTPException(400, "Неизвестная категория")
    url = _project_url(body.url)
    tg = _project_url(body.tg_url, optional=True)
    if body.category == "community" and urlsplit(url).hostname not in ("t.me", "telegram.me"):
        raise HTTPException(400, "Нужна ссылка на Telegram-чат")
    if "t.me/negadaibot" in {identity.telegram_target(url),identity.telegram_target(tg)} and body.category != "author":
        raise HTTPException(400, "«Не гадай» относится к авторским проектам")
    if len(body.name.strip())<2 or len(body.short_desc.strip())<5:
        raise HTTPException(400, "Заполни название и описание")
    try:
        key=ingest.dup_key(url)
    except ValueError:
        raise HTTPException(400, "Некорректная ссылка")
    matches=[p for p in await db.q("SELECT id,url,status FROM projects WHERE status IN ('approved','pending','archived')") if ingest.dup_key(p["url"])==key]
    if any(p["status"]=="archived" for p in matches):
        raise HTTPException(409, "Проект в архиве — восстанови его")
    if any(p["status"]=="approved" for p in matches):
        raise HTTPException(409, "Проект уже есть — открой карточку и обнови информацию")
    if len(matches)>1:
        raise HTTPException(409, "Найдены дубли в старой очереди")
    fields=(body.name.strip(),body.category,body.short_desc.strip(),body.description.strip(),url,tg,user["id"])
    if matches:
        # Explicit owner submission of the same project replaces the unapproved candidate,
        # preserving its ID, existing evidence and reviews. Never publish other pending rows.
        pid=matches[0]["id"]
        changed=await db.run_rc("""UPDATE projects SET name=?,category=?,short_desc=?,description=?,url=?,tg_url=?,submitted_by=?,ref_orig=''
                         WHERE id=? AND status='pending'""", (*fields,pid))
        if not changed:
            raise HTTPException(409, "Карточка изменилась; попробуй ещё раз")
    else:
        pid=await db.run("""INSERT INTO projects(name,category,short_desc,description,url,tg_url,submitted_by,status,created_at)
                           VALUES(?,?,?,?,?,?,?,'pending',?)""",(*fields,int(time.time())))
    if body.editor_facts is not None:
        await db.run("UPDATE projects SET editor_facts=? WHERE id=?", (_editor_json(body.editor_facts), pid))
    if body.category not in ("author","community"):
        await ingest.save_project_ref(url)
        await approve_project(pid)
    else:
        await db.run("UPDATE projects SET status='approved' WHERE id=?", (pid,))
    return {"id":pid,"status":"approved"}


# ───────────── предложения (только в закрытый админский чат) ─────────────
_suggestion_lock = asyncio.Lock()


class SuggestionIn(BaseModel):
    url: str = Field(min_length=3, max_length=300)
    name: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=500)


@router.post("/suggestions")
async def suggest_project(body: SuggestionIn, user=Depends(current_user)):
    url = _project_url(body.url)
    name, note = body.name.strip(), body.note.strip()
    if not bot:
        raise HTTPException(503, "Поддержка пока не подключена")
    # No suggestion can create, approve, edit or replace a catalogue card.
    async with _suggestion_lock:
        target = await db.q1("SELECT chat_id FROM support_chat WHERE singleton=1")
        if not target:
            raise HTTPException(503, "Чат поддержки пока не подключён")
        now = int(time.time())
        await db.run("DELETE FROM suggestion_attempts WHERE ts<=?", (now-86400,))
        used = await db.q1("SELECT COUNT(*) n FROM suggestion_attempts WHERE user_id=?", (user["id"],))
        total = await db.q1("SELECT COUNT(*) n FROM suggestion_attempts")
        if used["n"] >= 3 or total["n"] >= 100:
            raise HTTPException(429, "Лимит предложений на сегодня исчерпан. Попробуй завтра.")
        # Reserve the attempt before network I/O, to suppress double taps and spam.
        await db.run("INSERT INTO suggestion_attempts(user_id,ts) VALUES(?,?)", (user["id"],now))
        chat_id = target["chat_id"]
    who = "@" + user["username"] if user.get("username") else "без публичного username"
    text = ("📨 Новое предложение Radarapps\n"
            f"Название: {name or 'не указано'}\n"
            f"Ссылка: {url}\n"
            f"Что известно: {note or 'не указано'}\n"
            f"От: {who}\n\n"
            "Ссылка от пользователя, не проверена. Не опубликовано.")
    try:
        chat = await bot.get_chat(chat_id)
        if chat.type not in ("group", "supergroup") or chat.username or getattr(chat,"active_usernames",None):
            raise ValueError("Support group is not private")
        await bot.send_message(chat_id, text, parse_mode=None, disable_web_page_preview=True)
    except Exception:
        # Do not claim delivery or automatically resend on an ambiguous failure.
        raise HTTPException(503, "Не удалось подтвердить отправку предложения. Попробуй позже.")
    return {"ok": True}


# ───────────── голоса, вердикты, избранное ─────────────
@router.post("/projects/{pid}/vote")
async def vote(pid: int, body: VoteIn, user=Depends(current_user)):
    await _approved_project(pid)
    if body.value == 0:
        await db.run("DELETE FROM votes WHERE project_id=? AND user_id=?", (pid, user["id"]))
    else:
        await db.run(
            """INSERT INTO votes(project_id, user_id, value) VALUES(?,?,?)
               ON CONFLICT(project_id, user_id) DO UPDATE SET value=excluded.value""",
            (pid, user["id"], body.value),
        )
        await social.award(user["id"], f"vote:{pid}", social.XP["vote"])
    return await services.get_project(pid, user["id"])


@router.post("/projects/{pid}/verdict")
async def verdict(pid: int, body: VerdictIn, user=Depends(current_user)):
    await _approved_project(pid)
    if body.verdict is None:
        await db.run("DELETE FROM verdicts WHERE project_id=? AND user_id=?", (pid, user["id"]))
    elif body.verdict in ("paid", "unpaid", "scam"):
        await db.run(
            """INSERT INTO verdicts(project_id, user_id, verdict, ts) VALUES(?,?,?,?)
               ON CONFLICT(project_id, user_id) DO UPDATE SET verdict=excluded.verdict, ts=excluded.ts""",
            (pid, user["id"], body.verdict, int(time.time())),
        )
        await social.award(user["id"], f"verdict:{pid}", social.XP["verdict"])
    else:
        raise HTTPException(400, "Неизвестный вердикт")
    return await services.get_project(pid, user["id"])


@router.post("/projects/{pid}/favorite")
async def favorite(pid: int, body: FavIn, user=Depends(current_user)):
    await _approved_project(pid)
    if body.on:
        await db.run("INSERT OR IGNORE INTO favorites(project_id, user_id) VALUES(?,?)", (pid, user["id"]))
    else:
        await db.run("DELETE FROM favorites WHERE project_id=? AND user_id=?", (pid, user["id"]))
    return await services.get_project(pid, user["id"])


@router.get("/favorites")
async def favorites(user=Depends(current_user)):
    rows = await db.q("SELECT project_id FROM favorites WHERE user_id=?", (user["id"],))
    items = await services.list_projects(user["id"], only_ids={r["project_id"] for r in rows})
    return {"items": items, "total": len(items)}


# ───────────── комментарии ─────────────
@router.post("/projects/{pid}/scan")
async def scan(pid: int, user=Depends(current_user)):
    """Проверка проекта на скам по кнопке: свежие данные о домене, сертификате, сайте и отзывах в сети.
    Свежая (до SCAN_CACHE_HOURS часов) проверка отдаётся из кэша и лимит не тратит."""
    p = await db.q1("SELECT id, scan_ts FROM projects WHERE id=? AND status='approved'", (pid,))
    if not p:
        raise HTTPException(404, "Проект не найден")
    now = int(time.time())
    if p["scan_ts"] > now - config.SCAN_CACHE_HOURS * 3600:
        res = await services.get_project(pid, user["id"])
        res["scan"] = {"cached": True, "ts": p["scan_ts"]}
        return res
    if not user["is_admin"]:
        pro = bool((await db.q1("SELECT pro_until FROM users WHERE id=?", (user["id"],)) or {}).get("pro_until", 0) > now)
        limit = config.SCAN_PER_DAY_PRO if pro else config.SCAN_PER_DAY
        used = (await db.q1("SELECT COUNT(*) n FROM scans WHERE user_id=? AND ts>?", (user["id"], now - 86400)))["n"]
        if used >= limit:
            raise HTTPException(429, f"Лимит проверок на сегодня исчерпан ({limit})." + ("" if pro else " С PRO их больше."))
    await db.run("INSERT INTO scans(project_id, user_id, ts) VALUES(?,?,?)", (pid, user["id"], now))
    await db.run("UPDATE projects SET scan_ts=? WHERE id=?", (now, pid))  # сразу, чтобы параллельные нажатия не дублировали работу
    try:
        await asyncio.wait_for(asyncio.gather(
            risk.intel_project(pid), siteinfo.analyze(pid, force=True), webintel.analyze(pid, force=True),
            return_exceptions=True), timeout=110)
    except asyncio.TimeoutError:
        pass
    res = await services.get_project(pid, user["id"])
    res["scan"] = {"cached": False, "ts": now}
    return res


@router.post("/projects/{pid}/earning")
async def add_earning(pid: int, body: EarnIn, user=Depends(current_user)):
    """Отчёт «сколько реально получил»: один на человека и проект, можно обновить."""
    await _approved_project(pid)
    if body.amount / body.days > 10000:
        raise HTTPException(400, "Слишком большая сумма в день, проверь цифры")
    n = await db.q1("SELECT COUNT(*) n FROM earnings WHERE user_id=? AND ts>?", (user["id"], int(time.time()) - 86400))
    if n["n"] >= 10:
        raise HTTPException(429, "Сегодня уже достаточно отчётов, продолжи завтра")
    await db.run(
        """INSERT INTO earnings(project_id, user_id, amount, days, ts) VALUES(?,?,?,?,?)
           ON CONFLICT(project_id, user_id) DO UPDATE SET amount=excluded.amount, days=excluded.days, ts=excluded.ts""",
        (pid, user["id"], round(body.amount, 2), body.days, int(time.time())))
    await social.award(user["id"], f"earn:{pid}", social.XP["earn"])
    return await services.get_project(pid, user["id"])


@router.get("/projects/{pid}/comments")
async def comments(pid: int, user=Depends(current_user)):
    await _approved_project(pid)
    rows = await db.q(
        """SELECT c.id, c.user_id, c.parent_id, c.text, c.created_at, u.first_name, u.username, u.xp, u.pro_until,
             (SELECT COUNT(*) FROM comment_likes l WHERE l.comment_id=c.id) AS likes,
             EXISTS(SELECT 1 FROM comment_likes l WHERE l.comment_id=c.id AND l.user_id=?) AS liked
           FROM comments c JOIN users u ON u.id=c.user_id
           WHERE c.project_id=? AND c.is_deleted=0 ORDER BY c.created_at ASC""",
        (user["id"], pid),
    )
    owner = (await db.q1("SELECT owner_id FROM projects WHERE id=?", (pid,)))["owner_id"]
    for r in rows:
        r["is_team"] = bool(owner) and r["user_id"] == owner
        r["pro"] = r.pop("pro_until") > time.time()
        r["title"] = social.level_info(r.pop("xp"))["title"]
        r["liked"] = bool(r["liked"])
        r["can_delete"] = user["is_admin"] or r["user_id"] == user["id"]
        r["is_admin_author"] = r["user_id"] in config.ADMIN_IDS
    return {"items": rows}


@router.post("/projects/{pid}/comments")
async def add_comment(pid: int, body: CommentIn, user=Depends(current_user)):
    await _approved_project(pid)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Пустой комментарий")
    last = await db.q1("SELECT MAX(created_at) t FROM comments WHERE user_id=?", (user["id"],))
    if last and last["t"] and time.time() - last["t"] < 5:
        raise HTTPException(429, "Не так быстро — подожди пару секунд")
    parent = body.parent_id
    if parent:
        par = await db.q1("SELECT id, parent_id FROM comments WHERE id=? AND project_id=? AND is_deleted=0", (parent, pid))
        if not par:
            raise HTTPException(400, "Комментарий для ответа не найден")
        parent = par["parent_id"] or par["id"]  # один уровень вложенности
    cid = await db.run(
        "INSERT INTO comments(project_id, user_id, parent_id, text, created_at) VALUES(?,?,?,?,?)",
        (pid, user["id"], parent, text, int(time.time())),
    )
    await services.add_event("comment", pid, user["id"], text[:140], cid)
    await social.award_comment(user["id"], cid)
    proj = await db.q1("SELECT name, owner_id FROM projects WHERE id=?", (pid,))
    if proj["owner_id"] and proj["owner_id"] != user["id"]:
        who = user["first_name"] or user["username"] or "Пользователь"
        safe_who = html.escape(services.hide_links(who))
        safe_text = html.escape(services.hide_links(text)[:200])  # ссылки прячем до обрезки
        asyncio.create_task(notify_users(
            [proj["owner_id"]], f"💬 Новый комментарий к <b>{html.escape(proj['name'])}</b> от {safe_who}:\n{safe_text}", pid))
    return {"id": cid}


@router.post("/comments/{cid}/like")
async def like_comment(cid: int, user=Depends(current_user)):
    if not await db.q1("SELECT id FROM comments WHERE id=? AND is_deleted=0", (cid,)):
        raise HTTPException(404, "Комментарий не найден")
    had = await db.q1("SELECT 1 x FROM comment_likes WHERE comment_id=? AND user_id=?", (cid, user["id"]))
    if had:
        await db.run("DELETE FROM comment_likes WHERE comment_id=? AND user_id=?", (cid, user["id"]))
    else:
        await db.run("INSERT INTO comment_likes(comment_id, user_id) VALUES(?,?)", (cid, user["id"]))
    else_author = await db.q1("SELECT user_id FROM comments WHERE id=?", (cid,))
    if not had and else_author["user_id"] != user["id"]:
        await social.award(else_author["user_id"], f"like:{cid}:{user['id']}", social.XP["like"])
    n = await db.q1("SELECT COUNT(*) n FROM comment_likes WHERE comment_id=?", (cid,))
    return {"liked": not had, "likes": n["n"]}


@router.delete("/comments/{cid}")
async def delete_comment(cid: int, user=Depends(current_user)):
    c = await db.q1("SELECT user_id FROM comments WHERE id=?", (cid,))
    if not c:
        raise HTTPException(404, "Комментарий не найден")
    if c["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(403, "Нельзя удалить чужой комментарий")
    await db.run("UPDATE comments SET is_deleted=1 WHERE id=? OR parent_id=?", (cid, cid))
    await db.run("DELETE FROM events WHERE type='comment' AND ref IN (SELECT id FROM comments WHERE id=? OR parent_id=?)", (cid, cid))
    return {"ok": True}


# ───────────── лента и рейтинг ─────────────
@router.get("/feed")
async def feed(user=Depends(current_user)):
    rows = await db.q(
        """SELECT e.id, e.type, e.ts, e.text, e.project_id, p.name AS project_name, p.category,
                  u.first_name, u.username
           FROM events e JOIN projects p ON p.id=e.project_id AND p.status='approved' AND p.category NOT IN ('author','community')
           LEFT JOIN users u ON u.id=e.user_id
           WHERE NOT (e.type='comment' AND EXISTS(SELECT 1 FROM comments c WHERE c.id=e.ref AND c.is_deleted=1))
           ORDER BY e.ts DESC LIMIT 60"""
    )
    return {"items": rows}


@router.get("/leaderboard")
async def leaderboard(user=Depends(current_user)):
    items = await services.list_projects(user["id"], sort="trust")
    voted = [p for p in items if p["up"] + p["down"] + p["paid"] + p["unpaid"] + p["scam"] >= 1]
    people = await db.q(
        """SELECT id, first_name, username, xp, pro_until,
             (SELECT COUNT(*) FROM comments c WHERE c.user_id=users.id AND c.is_deleted=0) AS comments,
             (SELECT COUNT(*) FROM comment_likes l JOIN comments c ON c.id=l.comment_id
               WHERE c.user_id=users.id AND c.is_deleted=0) AS likes
           FROM users WHERE xp>0 ORDER BY xp DESC LIMIT 20"""
    )
    for p in people:
        p["karma"] = p["xp"]
        p["title"] = social.level_info(p["xp"])["title"]
        p["pro"] = p.pop("pro_until") > time.time()
        p["is_me"] = p["id"] == user["id"]
    return {"projects": voted[:30], "people": people}


# ───────────── статистика, владельцы, пруфы, профиль, оплата ─────────────
def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


async def _owner_or_admin(pid: int, user: dict) -> dict:
    p = await db.q1("SELECT * FROM projects WHERE id=?", (pid,))
    if not p:
        raise HTTPException(404, "Проект не найден")
    if not (user["is_admin"] or (p["owner_id"] and p["owner_id"] == user["id"])):
        raise HTTPException(403, "Только для владельца проекта")
    return p


@router.post("/projects/{pid}/hit")
async def hit(pid: int, body: HitIn, user=Depends(current_user)):
    if body.kind not in ("view", "click"):
        raise HTTPException(400, "bad kind")
    p = await db.q1("SELECT owner_id FROM projects WHERE id=? AND status='approved'", (pid,))
    if p and p["owner_id"] != user["id"] and not user["is_admin"]:
        await db.run("INSERT OR IGNORE INTO hits(project_id, user_id, day, kind) VALUES(?,?,?,?)",
                     (pid, user["id"], _today(), body.kind))
    return {"ok": True}


@router.get("/projects/{pid}/cabinet")
async def cabinet(pid: int, user=Depends(current_user)):
    p = await _owner_or_admin(pid, user)
    days = [(datetime.now(timezone.utc) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(6, -1, -1)]
    rows = await db.q("SELECT day, kind, COUNT(*) n FROM hits WHERE project_id=? AND day>=? GROUP BY day, kind", (pid, days[0]))
    by = {(r["day"], r["kind"]): r["n"] for r in rows}
    tot = await db.q("SELECT kind, COUNT(*) n FROM hits WHERE project_id=? GROUP BY kind", (pid,))
    totals = {r["kind"]: r["n"] for r in tot}
    full = await services.get_project(pid, user["id"])
    return {
        "series": [{"day": d, "views": by.get((d, "view"), 0), "clicks": by.get((d, "click"), 0)} for d in days],
        "views": totals.get("view", 0), "clicks": totals.get("click", 0),
        "verified": bool(p["verified"]), "verify_requested": bool(p["verify_requested"]),
        "featured_until": p["featured_until"], "project": full,
        "prices": config.PRICES,
    }


@router.post("/projects/{pid}/claim")
async def claim(pid: int, body: ClaimIn, user=Depends(current_user)):
    p = await db.q1("SELECT id, owner_id FROM projects WHERE id=? AND status='approved'", (pid,))
    if not p:
        raise HTTPException(404, "Проект не найден")
    if p["owner_id"]:
        raise HTTPException(409, "У проекта уже есть владелец")
    if await db.q1("SELECT 1 x FROM claims WHERE project_id=? AND user_id=? AND status='pending'", (pid, user["id"])):
        raise HTTPException(409, "Заявка уже отправлена, ждём проверки")
    await db.run(
        """INSERT INTO claims(project_id, user_id, note, status, ts) VALUES(?,?,?, 'pending', ?)
           ON CONFLICT(project_id, user_id) DO UPDATE SET note=excluded.note, status='pending', ts=excluded.ts""",
        (pid, user["id"], body.note.strip(), int(time.time())),
    )
    asyncio.create_task(notify_admins_claim(pid, user["id"], body.note.strip()))
    return {"ok": True}


# ── пруфы ──
PROOF_DIR = os.path.join(os.path.dirname(config.DB_PATH) or ".", "proofs")


@router.get("/projects/{pid}/proofs")
async def proofs(pid: int, user=Depends(current_user)):
    await _approved_project(pid)
    rows = await db.q(
        """SELECT r.id, r.note, r.kind, r.created_at, u.first_name, u.username FROM proofs r JOIN users u ON u.id=r.user_id
           WHERE r.project_id=? AND r.status='approved' ORDER BY r.created_at DESC LIMIT 12""", (pid,))
    return {"items": rows}


SHOT_DIR = os.path.join(os.path.dirname(config.DB_PATH) or ".", "shots")


@router.get("/shots/{sid}/img")
async def shot_img(sid: int):
    r = await db.q1("SELECT s.file FROM project_shots s JOIN projects p ON p.id=s.project_id WHERE s.id=? AND p.status='approved'", (sid,))
    path = os.path.join(SHOT_DIR, r["file"]) if r and r["file"] else ""
    if not path or not os.path.isfile(path):
        raise HTTPException(404, "Нет изображения")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/proofs/{rid}/img")
async def proof_img(rid: int):
    r = await db.q1("SELECT r.file FROM proofs r JOIN projects p ON p.id=r.project_id WHERE r.id=? AND r.status='approved' AND p.status='approved'", (rid,))
    path = os.path.join(PROOF_DIR, r["file"]) if r else ""
    if not r or not os.path.isfile(path):
        raise HTTPException(404, "Нет изображения")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})


@router.post("/projects/{pid}/proofs")
async def add_proof(pid: int, body: ProofIn, user=Depends(current_user)):
    await _approved_project(pid)
    head, _, b64 = body.image.partition(",")
    try:
        raw = base64.b64decode(b64 or head, validate=False)
    except Exception:
        raise HTTPException(400, "Не удалось прочитать картинку")
    if raw[:3] == b"\xff\xd8\xff":
        ext = "jpg"
    elif raw[:8] == b"\x89PNG\r\n\x1a\n":
        ext = "png"
    else:
        raise HTTPException(400, "Нужна картинка JPG или PNG")
    if len(raw) > 2_000_000:
        raise HTTPException(400, "Картинка слишком большая")
    if await db.q1("SELECT 1 x FROM proofs WHERE project_id=? AND user_id=? AND kind=? AND (status='pending' OR (status='approved' AND created_at>?))", (pid, user["id"], body.kind, int(time.time())-7*86400)):
        raise HTTPException(409, "Есть пруф на модерации или принятый за последние 7 дней")
    day = await db.q1("SELECT COUNT(*) n FROM proofs WHERE user_id=? AND created_at>?", (user["id"], int(time.time()) - 86400))
    if day["n"] >= 5:
        raise HTTPException(429, "Не больше 5 пруфов в сутки")
    sha = hashlib.sha256(raw).hexdigest()
    if await db.q1("SELECT 1 x FROM proofs WHERE sha=? AND status IN ('pending','approved')", (sha,)):
        raise HTTPException(409, "Этот скриншот уже присылали. Нужен свой")
    os.makedirs(PROOF_DIR, exist_ok=True)
    rid = await db.run("INSERT INTO proofs(project_id, user_id, file, note, created_at, sha, kind) VALUES(?,?,?,?,?,?,?)",
                       (pid, user["id"], "tmp", body.note.strip(), int(time.time()), sha, body.kind))
    fname = f"{rid}.{ext}"
    with open(os.path.join(PROOF_DIR, fname), "wb") as f:
        f.write(raw)
    await db.run("UPDATE proofs SET file=? WHERE id=?", (fname, rid))
    asyncio.create_task(notify_admins_proof(rid))
    return {"id": rid, "status": "pending"}


# ── профиль и рефералы ──
@router.post("/ref")
async def ref(body: RefIn, user=Depends(current_user)):
    code = body.code[2:] if body.code.startswith("r_") else ""
    if code.isdigit():
        inviter = await social.register_ref(user["id"], int(code))
        if inviter:
            asyncio.create_task(notify_users([inviter], f"🎉 По твоей ссылке пришёл новый участник. +{social.XP['ref']} XP."))
    return {"ok": True}


@router.get("/profile")
async def profile(user=Depends(current_user)):
    u = await db.q1("SELECT xp, pro_until, refs FROM users WHERE id=?", (user["id"],))
    s = await db.q1(
        """SELECT (SELECT COUNT(*) FROM comments WHERE user_id=:u AND is_deleted=0) comments,
                  (SELECT COUNT(*) FROM comment_likes l JOIN comments c ON c.id=l.comment_id
                    WHERE c.user_id=:u AND c.is_deleted=0) likes,
                  (SELECT COUNT(*) FROM verdicts WHERE user_id=:u) verdicts,
                  (SELECT COUNT(*) FROM proofs WHERE user_id=:u AND status='approved') proofs,
                  (SELECT COUNT(*) FROM votes WHERE user_id=:u) votes,
                  (SELECT COUNT(*) FROM projects WHERE owner_id=:u) projects""", {"u": user["id"]})
    pro = u["pro_until"] > time.time()
    mine_ids = {r["id"] for r in await db.q("SELECT id FROM projects WHERE owner_id=?", (user["id"],))}
    mine = await services.list_projects(user["id"], only_ids=mine_ids)
    return {
        **social.level_info(u["xp"]),
        "pro": pro, "pro_until": u["pro_until"], "refs": u["refs"], **{k: s[k] for k in ("comments", "likes", "votes", "verdicts", "proofs")},
        "badges": social.badges({**s, "refs": u["refs"], "pro": pro}),
        "my_projects": mine, "bot": config.BOT_USERNAME,
        "prices": config.PRICES, "levels": [{"xp": t, "title": n} for t, n in social.LEVELS],
        "xp_rules": social.XP,
    }


# ── оплата Stars ──
@router.post("/pay")
async def pay(body: PayIn, user=Depends(current_user)):
    if body.kind not in config.PRICES:
        raise HTTPException(400, "Неизвестный товар")
    if not bot:
        raise HTTPException(503, "Оплата недоступна")
    pid = None
    if body.kind != "pro":
        if not body.project_id:
            raise HTTPException(400, "Не указан проект")
        p = await _owner_or_admin(body.project_id, user)
        if p["status"] != "approved":
            raise HTTPException(400, "Проект ещё не одобрен")
        if body.kind == "verify" and p["verified"]:
            raise HTTPException(409, "Значок уже выдан")
        pid = p["id"]
    from aiogram.types import LabeledPrice
    price = config.PRICES[body.kind]
    name = config.PRODUCT_NAMES[body.kind]
    link = await bot.create_invoice_link(
        title=name[:32],
        description=(f"Проект: {p['name']}" if pid else "Оповещения о падении проектов, х3 лимит добавления, значок PRO")[:255],
        payload=f"{body.kind}:{pid or 0}",
        currency="XTR",
        prices=[LabeledPrice(label=name[:32], amount=price)],
    )
    return {"link": link, "stars": price}


# ───────────── халява ─────────────
@router.get("/deals")
async def deals_list(section: str = "vibe", user=Depends(current_user)):
    if section not in deals.SECTIONS:
        raise HTTPException(400, "Неизвестный раздел")
    return {"items": await deals.listing(section)}


@router.post("/deals/refresh")
async def deals_refresh(section: str = "vibe", user=Depends(current_user)):
    _admin(user)
    if section not in deals.SECTIONS:
        raise HTTPException(400, "Неизвестный раздел")
    if not deals.ai_enabled():
        raise HTTPException(400, "Для поиска нужен ключ нейросети в .env")
    task = asyncio.create_task(deals.find(section))
    try:
        new = await asyncio.wait_for(asyncio.shield(task), 100)  # не успели: поиск доработает сам
    except asyncio.TimeoutError:
        return {"running": True, "added": 0, "items": await deals.listing(section)}
    return {"running": False, "added": len(new), "items": await deals.listing(section)}


# ───────────── радар (только админ) ─────────────
def _admin(user):
    if not user["is_admin"]:
        raise HTTPException(403, "Только для админа")


def _project_url(raw: str, *, optional=False) -> str:
    if optional and not raw.strip():
        return ""
    url = services.normalize_url(raw)
    try:
        p = urlsplit(url)
        if (p.scheme not in ("http","https") or not p.hostname or "." not in p.hostname
                or p.username or p.password or p.port not in (None,80,443) or any(c.isspace() for c in url)):
            raise ValueError()
        ingest.dup_key(url)
    except ValueError:
        raise HTTPException(400, "Некорректная ссылка")
    return url


@router.get("/admin/projects/archived")
async def archived_projects(user=Depends(current_user)):
    _admin(user)
    return {"items": await db.q("SELECT id,name,category,short_desc,url,tg_url,description FROM projects WHERE status='archived' ORDER BY id DESC")}


@router.patch("/admin/projects/{pid}")
async def admin_edit_project(pid: int, body: SubmitIn, user=Depends(current_user)):
    _admin(user)
    if body.category not in config.CATEGORY_KEYS | {"author","community"}:
        raise HTTPException(400, "Неизвестная категория")
    old = await db.q1("SELECT id,url,status,category,editor_facts FROM projects WHERE id=?", (pid,))
    if not old or old["status"] not in ("approved","archived"):
        raise HTTPException(404, "Проект не найден")
    url, tg = _project_url(body.url), _project_url(body.tg_url, optional=True)
    if body.category == "community" and urlsplit(url).hostname not in ("t.me","telegram.me"):
        raise HTTPException(400, "Нужна ссылка на Telegram-чат")
    if "t.me/negadaibot" in {identity.telegram_target(url),identity.telegram_target(tg)}:
        # This is explicitly an entertainment bot, not an earning project.
        if body.category != "author":
            raise HTTPException(400, "«Не гадай» относится к авторским проектам")
    if any(ingest.dup_key(row["url"]) == ingest.dup_key(url) for row in await db.q(
            "SELECT url FROM projects WHERE id!=? AND status IN ('approved','pending','archived')", (pid,))):
        raise HTTPException(409, "Такой проект уже есть")
    if ingest.dup_key(url) != ingest.dup_key(old["url"]) and not (old["category"] == body.category == "community"):
        raise HTTPException(400, "Нельзя заменять проект другим: создай отдельную карточку, чтобы не переносить чужие отзывы")
    name, short = body.name.strip(), body.short_desc.strip()
    if len(name)<2 or len(short)<5:
        raise HTTPException(400,"Заполни название и описание")
    await db.run("UPDATE projects SET name=?,category=?,short_desc=?,description=?,url=?,tg_url=?,editor_facts=COALESCE(?,editor_facts) WHERE id=?",
                 (name,body.category,short,body.description.strip(),url,tg,_editor_json(body.editor_facts,old["editor_facts"]) if body.editor_facts is not None else None,pid))
    if body.category not in ("author","community"):
        await ingest.save_project_ref(url)
    return {"ok": True}


class AdminStatusIn(BaseModel):
    action: str = Field(pattern="^(archive|restore)$")


@router.post("/admin/projects/{pid}/status")
async def admin_project_status(pid: int, body: AdminStatusIn, user=Depends(current_user)):
    _admin(user)
    src, target = ("approved","archived") if body.action == "archive" else ("archived","approved")
    old = await db.q1("SELECT status,url FROM projects WHERE id=?", (pid,))
    if not old or old["status"] not in (src,target):
        raise HTTPException(404, "Проект не найден")
    if target == "approved":
        rows = await db.q("SELECT url FROM projects WHERE id!=? AND status IN ('approved','pending')",(pid,))
        if any(ingest.dup_key(p["url"]) == ingest.dup_key(old["url"]) for p in rows):
            raise HTTPException(409,"Уже есть активная карточка этого проекта")
    await db.run("UPDATE projects SET status=? WHERE id=? AND status=?", (target,pid,src))
    return {"ok":True,"status":target}


class AdminDeleteIn(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=500)


@router.delete("/admin/projects/{pid}")
async def admin_delete_project(pid: int, body: AdminDeleteIn, user=Depends(current_user)):
    _admin(user)
    old = await db.q1("SELECT id,name,status,featured_until,verify_requested FROM projects WHERE id=?", (pid,))
    if not old or old["status"] not in ("approved","archived"):
        raise HTTPException(404, "Проект не найден")
    if body.confirm_name != old["name"]:
        raise HTTPException(409, "Карточка изменилась. Открой её заново и подтверди удаление.")
    # No deletion during a promotion or an outstanding paid verification. A payment
    # record is retained for accounting even if the corresponding card is deleted later.
    if old["featured_until"] > time.time() or old["verify_requested"]:
        raise HTTPException(409, "Сначала заверши продвижение или проверку проекта")
    proofs = await db.q("SELECT id,file FROM proofs WHERE project_id=?", (pid,))
    shots = await db.q("SELECT id,file FROM project_shots WHERE project_id=?", (pid,))
    changed = await db.run_rc("""DELETE FROM projects WHERE id=? AND name=? AND status IN ('approved','archived')
                                AND featured_until<=? AND verify_requested=0""",
                              (pid, body.confirm_name, int(time.time())))
    if not changed:
        raise HTTPException(409, "Карточка изменилась. Обнови её перед удалением.")
    # DB records are gone, so archived/deleted public URLs are no longer servable.
    # Remove only the exact generated media names owned by this project's records.
    for rows, directory in ((proofs, PROOF_DIR), (shots, SHOT_DIR)):
        for row in rows:
            if not re.fullmatch(rf"{row['id']}\.(jpg|png)", row["file"] or ""):
                continue
            try:
                os.unlink(os.path.join(directory, row["file"]))
            except FileNotFoundError:
                pass
            except OSError:
                logging.getLogger(__name__).warning("Could not remove old project media %s",row["id"])
    return {"ok": True}


@router.get("/admin/users")
async def admin_users(response: Response, q: str = Query(default="", max_length=100),
                      offset: int = Query(default=0, ge=0),
                      limit: int = Query(default=50, ge=1, le=100),
                      user=Depends(current_user)):
    _admin(user)
    response.headers["Cache-Control"] = "no-store"
    # Telegram usernames are ASCII and case insensitive. Name and exact ID are also searchable.
    query=q.strip().lstrip("@")
    escaped=query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    pattern=f"%{escaped}%"
    where=" WHERE (COALESCE(username,'') LIKE ? ESCAPE '!' OR COALESCE(first_name,'') LIKE ? ESCAPE '!' OR CAST(id AS TEXT)=?)" if query else ""
    params=(pattern,pattern,query) if query else ()
    total=(await db.q1("SELECT COUNT(*) n FROM users"))["n"]
    matched=(await db.q1("SELECT COUNT(*) n FROM users"+where,params))["n"]
    rows=await db.q("SELECT id,username,first_name,created_at FROM users"+where+
                    " ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",(*params,limit,offset))
    return {"total":total,"matched":matched,"items":rows,"offset":offset,"has_more":offset+len(rows)<matched}


@router.get("/promos")
async def public_promos(q: str = "", user=Depends(current_user)):
    """Public Mini App feed: local indexed codes only, no post URLs, quotes or channels."""
    from . import radar
    q = q.strip()
    if q:
        try:
            query, _, rx = radar.promo_query(q)
        except ValueError as err:
            raise HTTPException(400, str(err))
        rows = await radar.promo_list(1000)
        rows = [r for r in rows if rx.search(r["service"] or r["context"] or "")]
    else:
        query = ""
        rows = await radar.promo_list()
    since = int(time.time()) - (14 if q else 7) * 86400
    return {"query": query, "promos": [
        {"code": r["code"], "service": r["service"], "last_ts": r["last_ts"]}
        for r in rows if r["last_ts"] >= since
    ][:30]}


@router.get("/radar")
async def radar_list(user=Depends(current_user)):
    from . import radar, tgindex
    _admin(user)
    promos = await radar.promo_list()
    return {"items": await radar.queue(), "promos": promos, "channels": await tgindex.count()}


@router.post("/radar/run")
async def radar_run(user=Depends(current_user)):
    from . import radar
    _admin(user)
    res = await asyncio.wait_for(radar.run(), timeout=100)
    return {"found": res["found"], "created": res["created"], "items": await radar.queue()}


@router.post("/radar/promos/refresh")
async def radar_promos_refresh(user=Depends(current_user)):
    from . import radar
    _admin(user)
    await radar.collect_promos()
    return {"promos": await radar.promo_list()}


class PromoSearchIn(BaseModel):
    query: str = Field(min_length=3, max_length=80)


@router.post("/radar/promos/search")
async def radar_promos_search(body: PromoSearchIn, user=Depends(current_user)):
    from . import radar
    _admin(user)
    try:
        return await radar.search_promos(body.query)
    except ValueError as err:
        raise HTTPException(400, str(err))


@router.post("/radar/{pid}/{action}")
async def radar_decide(pid: int, action: str, user=Depends(current_user)):
    _admin(user)
    if action not in ("approve", "reject"):
        raise HTTPException(400, "Неизвестное действие")
    if not await db.q1("SELECT pid FROM radar_pid WHERE pid=?", (pid,)):
        raise HTTPException(404, "Не из радара")
    if action == "approve":
        await approve_project(pid)
    else:
        await db.run("UPDATE projects SET status='rejected' WHERE id=?", (pid,))
    return {"ok": True}
