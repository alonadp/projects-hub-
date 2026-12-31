import json
import re
import statistics
import time
from datetime import datetime, timezone

from . import db, risk, terms, webintel

BASE = """
SELECT p.*,
 (SELECT post_date FROM notion_review nr WHERE nr.project_id=p.id) AS notion_post_date,
 (SELECT COUNT(*) FROM votes v WHERE v.project_id=p.id AND v.value=1)  AS up,
 (SELECT COUNT(*) FROM votes v WHERE v.project_id=p.id AND v.value=-1) AS down,
 (SELECT COUNT(*) FROM verdicts d WHERE d.project_id=p.id AND d.verdict='paid')   AS paid,
 (SELECT COUNT(*) FROM verdicts d WHERE d.project_id=p.id AND d.verdict='unpaid') AS unpaid,
 (SELECT COUNT(*) FROM verdicts d WHERE d.project_id=p.id AND d.verdict='scam')   AS scam,
 (SELECT COUNT(*) FROM comments c WHERE c.project_id=p.id AND c.is_deleted=0) AS comments,
 (SELECT COUNT(*) FROM favorites f WHERE f.project_id=p.id) AS favs,
 (SELECT value FROM votes v WHERE v.project_id=p.id AND v.user_id=:uid) AS my_vote,
 (SELECT verdict FROM verdicts d WHERE d.project_id=p.id AND d.user_id=:uid) AS my_verdict,
 EXISTS(SELECT 1 FROM favorites f WHERE f.project_id=p.id AND f.user_id=:uid) AS my_fav,
 (SELECT COUNT(DISTINCT r.user_id) FROM proofs r WHERE r.project_id=p.id AND r.status='approved' AND r.kind='payout') AS proofs,
 (SELECT AVG(ok)*100.0 FROM checks k WHERE k.project_id=p.id AND k.ts>:since) AS uptime,
 (SELECT COUNT(*) FROM checks k WHERE k.project_id=p.id AND k.ts>:since) AS checks_n
FROM projects p
"""


def trust_score(up, down, paid, unpaid, scam, uptime, online, proofs=0, ext=None):
    """Индекс доверия 0..100: голоса 30% + выплаты 45% + аптайм 25%.
    Если есть внешние данные (поиск в сети, Telegram-канал): голоса 25% + выплаты 35% + аптайм 20% + внешние 20%.
    Сглаживание Лапласа — пока голосов мало, оценка держится около середины."""
    vote = (up + 1) / (up + down + 2)
    paid = paid + proofs  # подтверждённый пруфом отзыв «платит» весит вдвое
    pay = (paid + 1) / (paid + unpaid + 2 * scam + 2)
    upt = (uptime if uptime is not None else 90.0) / 100.0
    if ext is None:
        score = round(100 * (0.30 * vote + 0.45 * pay + 0.25 * upt))
    else:
        score = round(100 * (0.25 * vote + 0.35 * pay + 0.20 * upt + 0.20 * ext))
        if ext < 0.3:
            score = min(score, 55)  # в сети пишут о проблемах: высокий балл не даём
    total = paid + unpaid + scam
    flag = scam >= 3 and total > 0 and scam / total >= 0.4
    if online == 0:
        score = min(score, 45)
    if flag:
        score = min(score, 25)
    level = "good" if score >= 70 else "mid" if score >= 45 else "bad"
    return score, level, flag


def _auto_facts(r: dict, site: dict | None, conditions: dict | None = None) -> dict:
    """Если вручную не заполнено: берём из описания проекта и из разбора сайта (только то, что там прямо сказано)."""
    from .ingest import post_facts
    f = post_facts(f"{r['short_desc']} {r['description']}")
    mw = (site or {}).get("min_withdrawal") if site else None
    if not f.get("min_out") and isinstance(mw, dict) and mw.get("amount") is not None:
        f["min_out"] = f"{mw['amount']} {mw.get('currency') or ''}".strip()
    inv = (site or {}).get("needs_investment") if site else None
    if not f.get("invest") and inv is not None:
        f["invest"] = "small" if inv else "none"
    if (conditions or {}).get("investment") in ("mixed", "deposit", "required") and f.get("invest") == "none":
        f.pop("invest")
    return f


def enrich(r: dict, uid: int) -> dict:
    # аптайм сглаживаем: одна случайная неудача не должна ронять оценку (вес «априорных» 5 проверок на 90%)
    n = r["checks_n"] or 0
    smooth = None if r["uptime"] is None else (r["uptime"] * n + 90.0 * 5) / (n + 5)
    ext = _ext(r.get("ext_info"))
    score, level, flag = trust_score(
        r["up"], r["down"], r["paid"], r["unpaid"], r["scam"], smooth, r["online"], r["proofs"],
        webintel.ext_score(ext)
    )
    now = int(time.time())
    site = _site(r.get("site_info"))
    conditions = terms.inspect(site, (ext or {}).get("web"))
    try:
        bl = json.loads(r["bl_info"]) if r.get("bl_info") else None
    except ValueError:
        bl = None
    rk = risk.compute(up=r["up"], down=r["down"], paid=r["paid"], unpaid=r["unpaid"], scam=r["scam"], proofs=r["proofs"],
                      uptime=smooth, online=r["online"], verified=bool(r["verified"]), url=r["url"],
                      domain_created=r["domain_created"], ssl_state=r["ssl_state"], ext=ext, now=now,
                      page=(site or {}).get("page"), bl=bl)
    if bl and bl.get("hit"):  # в чёрном списке фишинга: доверие не выше 20
        score, level, flag = min(score, 20), "bad", True
    # Age of a mention is not the project's launch date or proof of operation.
    dates = []
    source_date = r.get("notion_post_date") or ""
    m = re.search(r"Дата поста в таблице:\s*(\d{4}-\d{2}-\d{2})", r.get("description") or "")
    for d in (source_date, m.group(1) if m else ""):
        try:
            if d and datetime.strptime(d, "%Y-%m-%d").date() <= datetime.now(timezone.utc).date():
                dates.append(d)
        except ValueError:
            pass
    earliest = ((ext or {}).get("web") or {}).get("tg_posts") or {}
    if earliest.get("earliest"):
        try:
            d = datetime.fromtimestamp(earliest["earliest"], timezone.utc).date().isoformat()
            if d <= datetime.now(timezone.utc).date().isoformat():
                dates.append(d)
        except (ValueError, TypeError, OSError, OverflowError):
            pass
    try:
        manual = json.loads(r.get("editor_facts") or "{}")
    except (ValueError, TypeError):
        manual = {}
    if not isinstance(manual, dict):
        manual = {}
    manual = {k:v for k,v in manual.items() if k in {
        "min_out","invest","pay_speed","history","how","countries","checked","payouts"
    } and isinstance(v,str) and v}
    return {
        "editor_facts": manual,
        "known_since": min(dates) if dates else "",
        "site": site, "ext": ext, "terms": conditions, "blocklist": bl if bl and bl.get("hit") else None,
        "risk": rk, "domain_created": r["domain_created"],
        "domain": risk.domain_info(r["url"], r["domain_created"], now), "ssl_state": r["ssl_state"],
        "id": r["id"], "name": r["name"], "category": r["category"],
        "short_desc": r["short_desc"], "description": r["description"],
        "url": r["url"], "tg_url": r["tg_url"], "status": r["status"],
        "created_at": r["created_at"], "online": r["online"],
        "latency": r["last_latency"], "last_check": r["last_check"],
        "uptime": None if r["uptime"] is None else round(r["uptime"], 1),
        "up": r["up"], "down": r["down"],
        "paid": r["paid"], "unpaid": r["unpaid"], "scam": r["scam"],
        "comments": r["comments"], "favs": r["favs"],
        "my_vote": r["my_vote"] or 0, "my_verdict": r["my_verdict"], "my_fav": bool(r["my_fav"]),
        "trust": score, "level": level, "flag": flag,
        "mine": r["submitted_by"] == uid,
        "verified": bool(r["verified"]), "proofs": r["proofs"],
        "min_out": manual.get("min_out") or r["min_out"] or _auto_facts(r, site, conditions).get("min_out", ""), "invest": manual.get("invest") or r["invest"] or _auto_facts(r, site, conditions).get("invest", ""), "difficulty": r["difficulty"], "pay_speed": manual.get("pay_speed") or r["pay_speed"],
        "checked": manual.get("checked") or r["checked"], "checked_at": r["checked_at"], "geo": r["geo"],
        "featured": r["featured_until"] > now, "featured_until": r["featured_until"],
        "has_owner": bool(r["owner_id"]), "is_owner": bool(r["owner_id"]) and r["owner_id"] == uid,
    }


def _ext(raw) -> dict | None:
    try:
        d = json.loads(raw) if raw else None
    except ValueError:
        return None
    return d if d and (d.get("web") or d.get("tg")) else None


def _site(raw) -> dict | None:
    try:
        d = json.loads(raw) if raw else None
    except ValueError:
        return None
    return d if d and (d.get("page") or d.get("min_withdrawal") or d.get("withdraw_methods") or d.get("how") or d.get("claimed_income")
                       or d.get("investment_details") or d.get("fee_percent") is not None or d.get("needs_investment") is not None) else None


async def earn_stats(pid: int, uid: int) -> dict:
    """Что реально получают люди: медиана дохода в день (в $) по отчётам пользователей. До 3 отчётов цифру не показываем."""
    rows = await db.q(
        """SELECT e.user_id, e.amount, e.days,
                  EXISTS(SELECT 1 FROM proofs r WHERE r.project_id=e.project_id AND r.user_id=e.user_id AND r.status='approved' AND r.kind='payout') AS pr
           FROM earnings e WHERE e.project_id=?""", (pid,))
    daily = sorted(r["amount"] / r["days"] for r in rows)
    mine = next(({"amount": r["amount"], "days": r["days"]} for r in rows if r["user_id"] == uid), None)
    out = {"n": len(rows), "with_proof": sum(r["pr"] for r in rows), "mine": mine, "median": None, "low": None, "high": None}
    if len(rows) >= 3:
        q = statistics.quantiles(daily, n=4, method="inclusive") if len(daily) >= 4 else [daily[0], statistics.median(daily), daily[-1]]
        out.update(median=round(statistics.median(daily), 2), low=round(q[0], 2), high=round(q[2], 2))
    return out


def _since() -> int:
    return int(time.time()) - 7 * 86400


async def get_project(pid: int, uid: int) -> dict | None:
    rows = await db.q(BASE + " WHERE p.id=:pid", {"uid": uid, "since": _since(), "pid": pid})
    if not rows:
        return None
    p = enrich(rows[0], uid)
    p["earn"] = await earn_stats(pid, uid)
    p["shots"] = [r["id"] for r in await db.q("SELECT id FROM project_shots WHERE project_id=? ORDER BY id", (pid,))]
    return p


async def list_projects(uid: int, *, only_ids=None, cat=None, q=None, sort="trust") -> list[dict]:
    condition = "p.category IN ('author','community')" if cat in ("author","community") else "p.category NOT IN ('author','community')"
    rows = await db.q(BASE + " WHERE p.status='approved' AND " + condition, {"uid": uid, "since": _since()})
    items = [enrich(r, uid) for r in rows]
    if only_ids is not None:
        items = [p for p in items if p["id"] in only_ids]
    if cat and cat != "all":
        items = [p for p in items if p["category"] == cat]
    if q:
        needle = q.casefold()
        items = [p for p in items if needle in p["name"].casefold() or needle in p["short_desc"].casefold()]
    keys = {
        "trust": lambda p: (-p["trust"], -p["up"], p["id"]),
        "new": lambda p: -p["created_at"],
        "popular": lambda p: -(p["favs"] * 2 + p["up"]),
        "discussed": lambda p: -p["comments"],
    }
    items.sort(key=keys.get(sort, keys["trust"]))
    return items


async def add_event(type_: str, project_id: int, user_id: int | None = None, text: str | None = None, ref: int | None = None):
    await db.run(
        "INSERT INTO events(type, project_id, user_id, text, ref, ts) VALUES(?,?,?,?,?,?)",
        (type_, project_id, user_id, text, ref, int(time.time())),
    )


async def favorite_user_ids(project_id: int) -> list[int]:
    rows = await db.q("SELECT user_id FROM favorites WHERE project_id=?", (project_id,))
    return [r["user_id"] for r in rows]


async def alert_user_ids(project_id: int) -> list[int]:
    """Кому слать алерт о падении/возврате: избранное + PRO-пользователи, которые голосовали за проект."""
    now = int(time.time())
    rows = await db.q(
        """SELECT user_id FROM favorites WHERE project_id=:p
           UNION
           SELECT u.id FROM users u WHERE u.pro_until>:now AND (
             EXISTS(SELECT 1 FROM votes v WHERE v.user_id=u.id AND v.project_id=:p) OR
             EXISTS(SELECT 1 FROM verdicts d WHERE d.user_id=u.id AND d.project_id=:p))""",
        {"p": project_id, "now": now},
    )
    return [r["user_id"] for r in rows]


# всё, что Telegram сам превращает в ссылку: адреса со схемой, @username, домены и IP
_LINK_RE = re.compile(
    r"[a-z][a-z0-9+.-]*://\S+|@\w{3,}|(?:[\w-]+[.。．｡])+(?:xn--[a-z0-9-]+|[^\W\d_]{2,})(?:[/?#:]\S*)?|(?:\d{1,3}\.){3}\d{1,3}\S*",
    re.IGNORECASE)


def hide_links(text: str) -> str:
    """Для чужого текста в сообщениях от имени бота: ссылки не должны быть кликабельными (защита от фишинга)."""
    return _LINK_RE.sub("[ссылка]", text or "")


def normalize_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    if u.startswith("@"):
        return "https://t.me/" + u[1:]
    if u.startswith(("t.me/", "telegram.me/")):
        return "https://" + u
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u
