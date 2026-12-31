import os

import aiosqlite

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY,
  username TEXT, first_name TEXT, photo_url TEXT,
  is_banned INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
-- Only the configured support destination and rate-limit timestamps are stored.
CREATE TABLE IF NOT EXISTS support_chat(
  singleton INTEGER PRIMARY KEY CHECK(singleton=1), chat_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS suggestion_attempts(
  user_id INTEGER NOT NULL, ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_suggestion_attempts ON suggestion_attempts(user_id,ts);
CREATE INDEX IF NOT EXISTS idx_suggestion_attempts_ts ON suggestion_attempts(ts);
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  short_desc TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL,
  tg_url TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',      -- pending | approved | rejected | archived
  submitted_by INTEGER,
  created_at INTEGER NOT NULL,
  online INTEGER,                              -- NULL = ещё не проверен, 1 / 0
  fails INTEGER NOT NULL DEFAULT 0,
  last_check INTEGER,
  last_latency INTEGER
);
CREATE INDEX IF NOT EXISTS idx_projects_status ON projects(status, category);

CREATE TABLE IF NOT EXISTS checks(
  project_id INTEGER NOT NULL, ts INTEGER NOT NULL,
  ok INTEGER NOT NULL, latency INTEGER, code INTEGER
);
CREATE INDEX IF NOT EXISTS idx_checks ON checks(project_id, ts);

CREATE TABLE IF NOT EXISTS votes(
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL, value INTEGER NOT NULL,
  PRIMARY KEY(project_id, user_id)
);
CREATE TABLE IF NOT EXISTS verdicts(
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  verdict TEXT NOT NULL,                       -- paid | unpaid | scam
  ts INTEGER NOT NULL,
  PRIMARY KEY(project_id, user_id)
);
CREATE TABLE IF NOT EXISTS comments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  parent_id INTEGER, text TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  is_deleted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_comments ON comments(project_id, created_at);
CREATE TABLE IF NOT EXISTS comment_likes(
  comment_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  PRIMARY KEY(comment_id, user_id)
);
CREATE TABLE IF NOT EXISTS favorites(
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  PRIMARY KEY(project_id, user_id)
);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,                          -- comment | project_added | status_down | status_up
  project_id INTEGER NOT NULL, user_id INTEGER,
  text TEXT, ref INTEGER, ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

CREATE TABLE IF NOT EXISTS xp_log(
  user_id INTEGER NOT NULL, key TEXT NOT NULL, amount INTEGER NOT NULL, ts INTEGER NOT NULL,
  PRIMARY KEY(user_id, key)
);
CREATE TABLE IF NOT EXISTS hits(                 -- уникальные просмотры/клики за день
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL,
  PRIMARY KEY(project_id, user_id, day, kind)
);
CREATE TABLE IF NOT EXISTS proofs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  file TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'payout',
  status TEXT NOT NULL DEFAULT 'pending',        -- pending | approved | rejected
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proofs ON proofs(project_id, status);
CREATE TABLE IF NOT EXISTS project_signals(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('withdrawal','terms')), note TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
  created_at INTEGER NOT NULL, reviewed_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_project_signals ON project_signals(project_id,status,created_at);
CREATE INDEX IF NOT EXISTS idx_signal_user ON project_signals(user_id,created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pending_signal ON project_signals(project_id,user_id,kind) WHERE status='pending';
CREATE TABLE IF NOT EXISTS live_watch(project_id INTEGER NOT NULL,user_id INTEGER NOT NULL,
  PRIMARY KEY(project_id,user_id));
CREATE TABLE IF NOT EXISTS claims(
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending', ts INTEGER NOT NULL,
  PRIMARY KEY(project_id, user_id)
);
CREATE TABLE IF NOT EXISTS notion_review(
  project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
  post_date TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '', mentions INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL DEFAULT 'ready'
);
CREATE TABLE IF NOT EXISTS ref_rules(            -- твои реф-ссылки по сайтам
  key TEXT PRIMARY KEY,                           -- rollercoin.com | t.me/username
  link TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS earnings(              -- сколько человек реально получил (в долларах)
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  amount REAL NOT NULL, days INTEGER NOT NULL, ts INTEGER NOT NULL,
  PRIMARY KEY(project_id, user_id)
);
CREATE TABLE IF NOT EXISTS scans(                 -- проверки «на скам» по кнопке (лимиты и учёт)
  project_id INTEGER NOT NULL, user_id INTEGER NOT NULL, ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scans_user ON scans(user_id, ts);
CREATE TABLE IF NOT EXISTS blocklist(host TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS blocklist_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS link_checks(key TEXT PRIMARY KEY, url TEXT NOT NULL, data TEXT NOT NULL, ts INTEGER NOT NULL);   -- кэш проверок любых ссылок
CREATE TABLE IF NOT EXISTS project_shots(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, file TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_shots ON project_shots(project_id);
CREATE TABLE IF NOT EXISTS radar_pid(pid INTEGER PRIMARY KEY, chans INTEGER NOT NULL DEFAULT 0, ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS radar_seen(key TEXT PRIMARY KEY, ts INTEGER NOT NULL, mentions INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS promo_codes(id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL, service TEXT, url TEXT, context TEXT, first_ts INTEGER NOT NULL, last_ts INTEGER NOT NULL, chans INTEGER NOT NULL DEFAULT 1, src TEXT, UNIQUE(code, service));
CREATE TABLE IF NOT EXISTS first_seen(key TEXT PRIMARY KEY, ts INTEGER NOT NULL);   -- когда проект впервые попал на проверку
CREATE TABLE IF NOT EXISTS tg_watch(username TEXT PRIMARY KEY, title TEXT, subs INTEGER, status TEXT NOT NULL, added_ts INTEGER NOT NULL, err TEXT);   -- каналы, чьи посты копим для поиска
CREATE TABLE IF NOT EXISTS tg_index(username TEXT NOT NULL, mid INTEGER NOT NULL, ts INTEGER NOT NULL, text TEXT, links TEXT, blob TEXT NOT NULL, PRIMARY KEY(username, mid));
CREATE INDEX IF NOT EXISTS idx_tgindex_ts ON tg_index(ts);
CREATE TABLE IF NOT EXISTS check_log(user_id INTEGER NOT NULL, key TEXT NOT NULL, ts INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_checklog_user ON check_log(user_id, ts);
CREATE TABLE IF NOT EXISTS deals(                 -- раздел «Халява»
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE, section TEXT NOT NULL,
  brand TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, how TEXT NOT NULL DEFAULT '', code TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '', until_ts INTEGER NOT NULL DEFAULT 0, src TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending', ts INTEGER NOT NULL          -- pending | approved | rejected
);
CREATE TABLE IF NOT EXISTS deal_answers(q TEXT PRIMARY KEY, data TEXT NOT NULL, ts INTEGER NOT NULL);   -- кэш списков по запросу
CREATE TABLE IF NOT EXISTS deal_asks(user_id INTEGER NOT NULL, ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS deal_channels(username TEXT PRIMARY KEY, section TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deal_seen(username TEXT NOT NULL, mid INTEGER NOT NULL, PRIMARY KEY(username, mid));
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL, kind TEXT NOT NULL, project_id INTEGER,
  stars INTEGER NOT NULL, charge_id TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'paid',           -- paid | refunded
  ts INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS cleanup_deleted_project
AFTER DELETE ON projects
BEGIN
  DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE project_id=OLD.id);
  DELETE FROM comments WHERE project_id=OLD.id;
  DELETE FROM checks WHERE project_id=OLD.id;
  DELETE FROM votes WHERE project_id=OLD.id;
  DELETE FROM verdicts WHERE project_id=OLD.id;
  DELETE FROM favorites WHERE project_id=OLD.id;
  DELETE FROM events WHERE project_id=OLD.id;
  DELETE FROM hits WHERE project_id=OLD.id;
  DELETE FROM proofs WHERE project_id=OLD.id;
  DELETE FROM project_signals WHERE project_id=OLD.id;
  DELETE FROM live_watch WHERE project_id=OLD.id;
  DELETE FROM claims WHERE project_id=OLD.id;
  DELETE FROM earnings WHERE project_id=OLD.id;
  DELETE FROM scans WHERE project_id=OLD.id;
  DELETE FROM project_shots WHERE project_id=OLD.id;
  DELETE FROM radar_pid WHERE pid=OLD.id;
END;
"""

MIGRATIONS = {
    "users": [("xp", "INTEGER NOT NULL DEFAULT 0"), ("pro_until", "INTEGER NOT NULL DEFAULT 0"),
              ("ref_by", "INTEGER"), ("refs", "INTEGER NOT NULL DEFAULT 0"), ("quiz", "TEXT NOT NULL DEFAULT ''")],
    "projects": [("min_out", "TEXT NOT NULL DEFAULT ''"), ("invest", "TEXT NOT NULL DEFAULT ''"), ("difficulty", "TEXT NOT NULL DEFAULT ''"),
                 ("pay_speed", "TEXT NOT NULL DEFAULT ''"), ("checked", "TEXT NOT NULL DEFAULT ''"), ("checked_at", "INTEGER NOT NULL DEFAULT 0"),
                 ("owner_id", "INTEGER"), ("verified", "INTEGER NOT NULL DEFAULT 0"),
                 ("featured_until", "INTEGER NOT NULL DEFAULT 0"),
                 ("verify_requested", "INTEGER NOT NULL DEFAULT 0"),
                 ("ref_orig", "TEXT NOT NULL DEFAULT ''"),
                 ("domain_created", "INTEGER NOT NULL DEFAULT 0"), ("ssl_state", "INTEGER NOT NULL DEFAULT 0"),
                 ("intel_ts", "INTEGER NOT NULL DEFAULT 0"), ("site_info", "TEXT NOT NULL DEFAULT ''"),
                 ("site_ts", "INTEGER NOT NULL DEFAULT 0"), ("ext_info", "TEXT NOT NULL DEFAULT ''"),
                 ("ext_ts", "INTEGER NOT NULL DEFAULT 0"), ("scan_ts", "INTEGER NOT NULL DEFAULT 0"),
                 ("bl_info", "TEXT NOT NULL DEFAULT ''"),
                 ("geo", "TEXT NOT NULL DEFAULT ''"), ("editor_facts", "TEXT NOT NULL DEFAULT '{}'")],          # '' не проверено | ua | world (Украина и другие)
    "notion_review": [("kind", "TEXT NOT NULL DEFAULT 'ready'")],
    "proofs": [("sha", "TEXT NOT NULL DEFAULT ''"), ("kind", "TEXT NOT NULL DEFAULT 'payout'")],
}

_db: aiosqlite.Connection | None = None


async def init() -> None:
    global _db
    folder = os.path.dirname(config.DB_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    _db = await aiosqlite.connect(config.DB_PATH)
    _db.row_factory = aiosqlite.Row
    await _db.execute("PRAGMA journal_mode=WAL")
    await _db.execute("PRAGMA foreign_keys=ON")
    await _db.executescript(SCHEMA)
    for table, cols in MIGRATIONS.items():
        have = {r["name"] for r in await q(f"PRAGMA table_info({table})")}
        for name, decl in cols:
            if name not in have:
                await _db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    # Owner's non-earning prediction bot must not appear in the earning catalogue.
    # Exact canonical identity only. Preserve the ID, referral URL, reviews and status.
    from .identity import telegram_target
    for p in await q("SELECT id,url,tg_url,category FROM projects WHERE category!='author'"):
        try:
            targets = {telegram_target(p["url"]), telegram_target(p["tg_url"])}
        except ValueError:
            continue
        if "t.me/negadaibot" in targets:
            await _db.execute("UPDATE projects SET category='author',name=?,short_desc=? WHERE id=?",
                              ("Не гадай", "Бот с предсказаниями", p["id"]))
    await _db.commit()


async def close() -> None:
    if _db:
        await _db.close()


async def q(sql: str, params=()) -> list[dict]:
    async with _db.execute(sql, params) as cur:
        rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def q1(sql: str, params=()) -> dict | None:
    rows = await q(sql, params)
    return rows[0] if rows else None


async def run_rc(sql: str, params=()) -> int:
    """Выполнить и вернуть число затронутых строк."""
    cur = await _db.execute(sql, params)
    await _db.commit()
    return cur.rowcount


async def run(sql: str, params=()) -> int:
    cur = await _db.execute(sql, params)
    await _db.commit()
    return cur.lastrowid
