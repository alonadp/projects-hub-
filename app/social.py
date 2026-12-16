"""XP, уровни, бейджи, рефералы."""
import time

from . import db

LEVELS = [(0, "Новичок"), (20, "Тестер"), (60, "Проверяющий"), (150, "Эксперт"), (400, "Легенда")]
XP = {"vote": 1, "verdict": 3, "comment": 2, "like": 1, "proof": 15, "ref": 10, "earn": 5}
COMMENT_XP_PER_DAY = 5


def level_info(xp: int) -> dict:
    idx = max(i for i, (t, _) in enumerate(LEVELS) if xp >= t)
    nxt = LEVELS[idx + 1][0] if idx + 1 < len(LEVELS) else None
    return {"level": idx + 1, "title": LEVELS[idx][1], "xp": xp, "base": LEVELS[idx][0], "next": nxt}


async def award(uid: int | None, key: str, amount: int) -> bool:
    """Начислить XP один раз за ключ (повторные действия не фармятся)."""
    if not uid:
        return False
    n = await db.run_rc(
        "INSERT OR IGNORE INTO xp_log(user_id, key, amount, ts) VALUES(?,?,?,?)",
        (uid, key, amount, int(time.time())),
    )
    if n:
        await db.run("UPDATE users SET xp = xp + ? WHERE id=?", (amount, uid))
    return bool(n)


async def award_comment(uid: int, cid: int) -> None:
    row = await db.q1(
        "SELECT COUNT(*) n FROM xp_log WHERE user_id=? AND key LIKE 'comment:%' AND ts>?",
        (uid, int(time.time()) - 86400),
    )
    if row["n"] < COMMENT_XP_PER_DAY:
        await award(uid, f"comment:{cid}", XP["comment"])


async def register_ref(new_uid: int, ref: int) -> int | None:
    """Привязать пришедшего к пригласившему. Только для нового пользователя (<1 ч). Возвращает id пригласившего."""
    if ref == new_uid:
        return None
    me = await db.q1("SELECT created_at, ref_by FROM users WHERE id=?", (new_uid,))
    if not me or me["ref_by"] or time.time() - me["created_at"] > 3600:
        return None
    if not await db.q1("SELECT 1 x FROM users WHERE id=?", (ref,)):
        return None
    await db.run("UPDATE users SET ref_by=? WHERE id=?", (ref, new_uid))
    await db.run("UPDATE users SET refs = refs + 1 WHERE id=?", (ref,))
    await award(ref, f"ref:{new_uid}", XP["ref"])
    return ref


def badges(s: dict) -> list[dict]:
    """s: comments, likes, verdicts, proofs, refs, pro, projects."""
    out = []
    if s["verdicts"] >= 1:
        out.append({"key": "first", "name": "Первый отзыв"})
    if s["proofs"] >= 1:
        out.append({"key": "proof", "name": "Пруф-мастер"})
    if s["comments"] >= 10:
        out.append({"key": "talk", "name": "Болтун"})
    if s["likes"] >= 10:
        out.append({"key": "liked", "name": "Любимец"})
    if s["refs"] >= 3:
        out.append({"key": "ref", "name": "Амбассадор"})
    if s["projects"] >= 1:
        out.append({"key": "owner", "name": "Владелец"})
    if s["pro"]:
        out.append({"key": "pro", "name": "PRO"})
    return out
