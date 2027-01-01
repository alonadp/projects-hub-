"""Community signals. A recent payout proof is evidence, not a promise of safety."""
import time

from . import db, services

DAY = 86400
FRESH_DAYS = 30
KINDS = {"withdrawal": "Проблема с выводом", "terms": "Изменились условия"}


async def snapshot(uid: int) -> dict:
    now = int(time.time())
    since = now - FRESH_DAYS * DAY
    projects = await services.list_projects(uid)
    proofs = {r["project_id"]: r for r in await db.q("""SELECT project_id, MAX(created_at) ts, COUNT(*) n
        FROM proofs WHERE status='approved' AND kind='payout' GROUP BY project_id""")}
    complaints = {r["project_id"]: r for r in await db.q("""SELECT v.project_id, MAX(v.ts) ts, COUNT(*) n
        FROM verdicts v JOIN users u ON u.id=v.user_id WHERE u.is_banned=0 AND v.verdict IN ('unpaid','scam') AND v.ts>=?
        GROUP BY v.project_id""", (since,))}
    signals = await db.q("""SELECT s.id,s.project_id,s.kind,s.note,s.created_at,s.reviewed_at FROM project_signals s
        JOIN projects p ON p.id=s.project_id WHERE s.status='approved' AND p.status='approved'
        ORDER BY s.created_at DESC,s.id DESC""")
    by_project = {}
    for s in signals:
        by_project.setdefault(s["project_id"], []).append(s)
    watching = {r["project_id"] for r in await db.q("SELECT project_id FROM live_watch WHERE user_id=?", (uid,))}
    items = []
    for p in projects:
        pid = p["id"]
        proof = proofs.get(pid, {})
        complaint = complaints.get(pid, {})
        history = by_project.get(pid, [])
        fresh = [s for s in history if s["created_at"] >= since]
        trouble = next((s for s in fresh if s["kind"] == "withdrawal"), None)
        terms = next((s for s in fresh if s["kind"] == "terms"), None)
        # Дата принадлежит именно выбранному сигналу. Общая оценка риска или
        # отсутствие свежего события не получают дату чужого скриншота/жалобы.
        if trouble:
            state, label, ts = "alert", "Принят сигнал о проблеме с выводом", trouble["created_at"]
        elif p["flag"] or p["risk"]["level"] == "high":
            state, label, ts = "alert", "Есть сильные сигналы риска", 0
        elif complaint:
            state, label, ts = "alert", "Новые жалобы · ещё не проверены", complaint["ts"]
        elif terms:
            state, label, ts = "stale", "Сообщение об изменении условий", terms["created_at"]
        elif proof.get("ts", 0) >= since:
            state, label, ts = "proof", "Свежий пруф выплаты принят", proof["ts"]
        else:
            state, label, ts = "stale", "Нет свежих принятых пруфов", 0
        items.append({"id": pid, "name": p["name"], "category": p["category"], "state": state,
                      "label": label, "signal_ts": ts, "proof_ts": proof.get("ts", 0),
                      "complaints": complaint.get("n", 0), "watching": pid in watching,
                      "signals": [{"kind": s["kind"], "label": KINDS[s["kind"]], "note": s["note"],
                                   "ts": s["created_at"]} for s in history[:3] if s["kind"] in KINDS]})
    items.sort(key=lambda p: (-p["signal_ts"], p["id"]))
    return {"items": items, "fresh_days": FRESH_DAYS, "ts": now}


async def pending() -> list[dict]:
    return await db.q("""SELECT s.id,s.project_id,s.kind,s.note,s.created_at,p.name
        FROM project_signals s JOIN projects p ON p.id=s.project_id
        WHERE s.status='pending' AND p.status='approved' ORDER BY s.created_at,s.id LIMIT 100""")


async def followers(pid: int) -> list[int]:
    return [r["user_id"] for r in await db.q("""SELECT w.user_id FROM live_watch w JOIN users u ON u.id=w.user_id
        WHERE w.project_id=? AND u.is_banned=0""", (pid,))]
