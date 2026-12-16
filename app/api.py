import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import config, db, services
from .auth import current_user
from .bot import notify_admins_new_project, approve_project

router = APIRouter(prefix="/api")


# ───────────── модели ─────────────
class SubmitIn(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    category: str
    url: str = Field(min_length=3, max_length=300)
    tg_url: str = Field(default="", max_length=300)
    short_desc: str = Field(min_length=5, max_length=120)
    description: str = Field(default="", max_length=1500)


class VoteIn(BaseModel):
    value: int = Field(ge=-1, le=1)  # 1 / -1 / 0 (снять)


class VerdictIn(BaseModel):
    verdict: str | None = None  # paid | unpaid | scam | null


class FavIn(BaseModel):
    on: bool


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    parent_id: int | None = None


async def _approved_project(pid: int) -> dict:
    p = await db.q1("SELECT id FROM projects WHERE id=? AND status='approved'", (pid,))
    if not p:
        raise HTTPException(404, "Проект не найден")
    return p


# ───────────── общее ─────────────
@router.get("/me")
async def me(user=Depends(current_user)):
    return {
        "user": user,
        "categories": [{"key": k, "name": n, "emoji": em} for k, n, em in config.CATEGORIES],
    }


@router.get("/projects")
async def projects(cat: str = "all", q: str = "", sort: str = "trust", user=Depends(current_user)):
    items = await services.list_projects(user["id"], cat=cat, q=q.strip()[:60], sort=sort)
    return {"items": items, "total": len(items)}


@router.get("/projects/{pid}")
async def project(pid: int, user=Depends(current_user)):
    p = await services.get_project(pid, user["id"])
    if not p or (p["status"] != "approved" and not (p["mine"] or user["is_admin"])):
        raise HTTPException(404, "Проект не найден")
    return p


@router.post("/projects")
async def submit(body: SubmitIn, user=Depends(current_user)):
    if body.category not in config.CATEGORY_KEYS:
        raise HTTPException(400, "Неизвестная категория")
    url = services.normalize_url(body.url)
    if "." not in url or " " in url:
        raise HTTPException(400, "Некорректная ссылка")
    tg = services.normalize_url(body.tg_url) if body.tg_url.strip() else ""
    if await db.q1("SELECT id FROM projects WHERE url=? AND status IN ('approved','pending')", (url,)):
        raise HTTPException(409, "Такой проект уже есть в каталоге или на модерации")
    if not user["is_admin"]:
        since = int(time.time()) - 86400
        row = await db.q1("SELECT COUNT(*) n FROM projects WHERE submitted_by=? AND created_at>?", (user["id"], since))
        if row["n"] >= config.MAX_SUBMITS_PER_DAY:
            raise HTTPException(429, f"Не больше {config.MAX_SUBMITS_PER_DAY} проектов в сутки")
    pid = await db.run(
        """INSERT INTO projects(name, category, short_desc, description, url, tg_url, status, submitted_by, created_at)
           VALUES(?,?,?,?,?,?, 'pending', ?, ?)""",
        (body.name.strip(), body.category, body.short_desc.strip(), body.description.strip(), url, tg,
         user["id"], int(time.time())),
    )
    if user["is_admin"]:
        await approve_project(pid)
        return {"id": pid, "status": "approved"}
    asyncio.create_task(notify_admins_new_project(pid))
    return {"id": pid, "status": "pending"}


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
@router.get("/projects/{pid}/comments")
async def comments(pid: int, user=Depends(current_user)):
    await _approved_project(pid)
    rows = await db.q(
        """SELECT c.id, c.user_id, c.parent_id, c.text, c.created_at, u.first_name, u.username,
             (SELECT COUNT(*) FROM comment_likes l WHERE l.comment_id=c.id) AS likes,
             EXISTS(SELECT 1 FROM comment_likes l WHERE l.comment_id=c.id AND l.user_id=?) AS liked
           FROM comments c JOIN users u ON u.id=c.user_id
           WHERE c.project_id=? AND c.is_deleted=0 ORDER BY c.created_at ASC""",
        (user["id"], pid),
    )
    for r in rows:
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
    await db.run("DELETE FROM events WHERE type='comment' AND ref=?", (cid,))
    return {"ok": True}


# ───────────── лента и рейтинг ─────────────
@router.get("/feed")
async def feed(user=Depends(current_user)):
    rows = await db.q(
        """SELECT e.id, e.type, e.ts, e.text, e.project_id, p.name AS project_name, p.category,
                  u.first_name, u.username
           FROM events e JOIN projects p ON p.id=e.project_id AND p.status='approved'
           LEFT JOIN users u ON u.id=e.user_id
           ORDER BY e.ts DESC LIMIT 60"""
    )
    return {"items": rows}


@router.get("/leaderboard")
async def leaderboard(user=Depends(current_user)):
    items = await services.list_projects(user["id"], sort="trust")
    voted = [p for p in items if p["up"] + p["down"] + p["paid"] + p["unpaid"] + p["scam"] >= 1]
    people = await db.q(
        """SELECT * FROM (
             SELECT u.id, u.first_name, u.username,
               (SELECT COUNT(*) FROM comments c WHERE c.user_id=u.id AND c.is_deleted=0) AS comments,
               (SELECT COUNT(*) FROM comment_likes l JOIN comments c ON c.id=l.comment_id
                 WHERE c.user_id=u.id AND c.is_deleted=0) AS likes
             FROM users u)
           WHERE comments + likes > 0
           ORDER BY (comments + 2*likes) DESC LIMIT 20"""
    )
    for p in people:
        p["karma"] = p["comments"] + 2 * p["likes"]
        p["is_me"] = p["id"] == user["id"]
    return {"projects": voted[:30], "people": people}
