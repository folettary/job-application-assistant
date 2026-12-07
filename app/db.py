"""Local SQLite storage. Everything lives in one file under ./data on her Mac."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(os.environ.get("JAA_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DB_PATH = DATA_DIR / "assistant.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    ats TEXT NOT NULL DEFAULT '',
    posting_text TEXT NOT NULL DEFAULT '',
    questions_text TEXT NOT NULL DEFAULT '',
    analysis TEXT,
    status TEXT NOT NULL DEFAULT 'saved',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS drafts (
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    updated_at TEXT NOT NULL,
    approved_at TEXT,
    PRIMARY KEY (job_id, kind)
);
CREATE TABLE IF NOT EXISTS draft_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    data TEXT NOT NULL,
    score INTEGER,
    assessment TEXT,
    score_sig TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    dismiss_reason TEXT NOT NULL DEFAULT '',
    job_id INTEGER,
    seen INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
"""

DRAFT_KINDS = ("resume", "cover_letter", "answers")
JOB_STATUSES = ("saved", "drafting", "ready", "applied", "interviewing", "offer", "rejected", "withdrawn")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.executescript(SCHEMA)


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# ---------- key/value ----------


def kv_get(key: str, default=None):
    with connect() as c:
        row = c.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def kv_set(key: str, value) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )


# ---------- jobs ----------


def _job_row(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["analysis"] = json.loads(d["analysis"]) if d["analysis"] else None
    return d


def list_jobs() -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY updated_at DESC").fetchall()
        drafts = c.execute("SELECT job_id, kind, status FROM drafts").fetchall()
    by_job: dict[int, dict] = {}
    for d in drafts:
        by_job.setdefault(d["job_id"], {})[d["kind"]] = d["status"]
    out = []
    for r in rows:
        j = _job_row(r)
        j.pop("posting_text", None)
        j["draft_status"] = by_job.get(j["id"], {})
        out.append(j)
    return out


def get_job(job_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _job_row(row) if row else None


def create_job(fields: dict) -> int:
    ts = now()
    with connect() as c:
        cur = c.execute(
            "INSERT INTO jobs (created_at, updated_at, company, title, url, ats, posting_text, questions_text, notes)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ts,
                ts,
                fields.get("company", ""),
                fields.get("title", ""),
                fields.get("url", ""),
                fields.get("ats", ""),
                fields.get("posting_text", ""),
                fields.get("questions_text", ""),
                fields.get("notes", ""),
            ),
        )
        return cur.lastrowid


UPDATABLE_JOB_FIELDS = {"company", "title", "url", "ats", "posting_text", "questions_text", "status", "notes", "analysis"}


def update_job(job_id: int, fields: dict) -> None:
    sets, vals = [], []
    for k, v in fields.items():
        if k not in UPDATABLE_JOB_FIELDS:
            continue
        if k == "analysis" and v is not None:
            v = json.dumps(v)
        sets.append(f"{k} = ?")
        vals.append(v)
    if not sets:
        return
    sets.append("updated_at = ?")
    vals.append(now())
    vals.append(job_id)
    with connect() as c:
        c.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", vals)


def delete_job(job_id: int) -> None:
    with connect() as c:
        c.execute("DELETE FROM jobs WHERE id = ?", (job_id,))


# ---------- drafts ----------


def get_drafts(job_id: int) -> dict:
    with connect() as c:
        rows = c.execute("SELECT * FROM drafts WHERE job_id = ?", (job_id,)).fetchall()
    out = {}
    for r in rows:
        d = dict(r)
        d["content"] = json.loads(d["content"])
        out[d["kind"]] = d
    return out


def get_draft(job_id: int, kind: str) -> dict | None:
    return get_drafts(job_id).get(kind)


def save_draft(job_id: int, kind: str, content, reason: str) -> None:
    """Store a new version. Any change puts the item back to 'draft' so she re-approves it."""
    ts = now()
    blob = json.dumps(content)
    with connect() as c:
        c.execute(
            "INSERT INTO drafts (job_id, kind, content, status, updated_at, approved_at) VALUES (?, ?, ?, 'draft', ?, NULL)"
            " ON CONFLICT(job_id, kind) DO UPDATE SET content = excluded.content, status = 'draft',"
            " updated_at = excluded.updated_at, approved_at = NULL",
            (job_id, kind, blob, ts),
        )
        c.execute(
            "INSERT INTO draft_history (job_id, kind, content, reason, created_at) VALUES (?, ?, ?, ?, ?)",
            (job_id, kind, blob, reason, ts),
        )
        c.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (ts, job_id))


def set_draft_status(job_id: int, kind: str, approved: bool) -> None:
    ts = now()
    with connect() as c:
        c.execute(
            "UPDATE drafts SET status = ?, approved_at = ? WHERE job_id = ? AND kind = ?",
            ("approved" if approved else "draft", ts if approved else None, job_id, kind),
        )
        c.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (ts, job_id))


def draft_history(job_id: int, kind: str) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, reason, created_at, content FROM draft_history WHERE job_id = ? AND kind = ? ORDER BY id DESC LIMIT 30",
            (job_id, kind),
        ).fetchall()
    return [{**dict(r), "content": json.loads(r["content"])} for r in rows]


# ---------- suggested jobs (leads) ----------
# status: new (in her feed) | hidden (filtered out by her preferences) | saved | dismissed | added (became a job)

LEAD_STATUSES = ("new", "hidden", "saved", "dismissed", "added")


def _lead_row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["data"] = json.loads(d["data"])
    d["assessment"] = json.loads(d["assessment"]) if d["assessment"] else None
    return d


def list_leads(statuses: tuple[str, ...] | None = None) -> list[dict]:
    q, args = "SELECT * FROM leads", ()
    if statuses:
        q += f" WHERE status IN ({','.join('?' * len(statuses))})"
        args = statuses
    with connect() as c:
        rows = c.execute(q + " ORDER BY COALESCE(score, -1) DESC, id DESC", args).fetchall()
    return [_lead_row(r) for r in rows]


def get_lead(lead_id: int) -> dict | None:
    with connect() as c:
        r = c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    return _lead_row(r) if r else None


def lead_by_key(key: str) -> dict | None:
    with connect() as c:
        r = c.execute("SELECT * FROM leads WHERE key = ?", (key,)).fetchone()
    return _lead_row(r) if r else None


def upsert_lead(key: str, source: str, data: dict) -> int:
    ts = now()
    with connect() as c:
        c.execute(
            "INSERT INTO leads (key, source, data, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET data = excluded.data, last_seen = excluded.last_seen",
            (key, source, json.dumps(data), ts, ts),
        )
        return c.execute("SELECT id FROM leads WHERE key = ?", (key,)).fetchone()["id"]


def update_lead(lead_id: int, **fields) -> None:
    allowed = {"score", "assessment", "score_sig", "status", "dismiss_reason", "job_id", "seen"}
    sets, vals = [], []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "assessment" and v is not None:
            v = json.dumps(v)
        sets.append(f"{k} = ?")
        vals.append(v)
    if sets:
        with connect() as c:
            c.execute(f"UPDATE leads SET {', '.join(sets)} WHERE id = ?", (*vals, lead_id))


def prune_leads(keep_keys: set[str]) -> None:
    """Drop feed leads that no longer turned up (closed postings or no longer matching). Keeps her choices."""
    with connect() as c:
        rows = c.execute("SELECT id, key FROM leads WHERE status IN ('new', 'hidden')").fetchall()
        stale = [r["id"] for r in rows if r["key"] not in keep_keys]
        c.executemany("DELETE FROM leads WHERE id = ?", [(i,) for i in stale])


def mark_leads_seen() -> None:
    with connect() as c:
        c.execute("UPDATE leads SET seen = 1 WHERE status = 'new'")


def job_urls() -> set[str]:
    with connect() as c:
        return {r["url"] for r in c.execute("SELECT url FROM jobs WHERE url != ''").fetchall()}
