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
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  short_desc TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL,
  tg_url TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',      -- pending | approved | rejected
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
"""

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


async def run(sql: str, params=()) -> int:
    cur = await _db.execute(sql, params)
    await _db.commit()
    return cur.lastrowid
