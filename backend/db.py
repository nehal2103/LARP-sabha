"""SQLite persistence layer with WAL mode, atomic helpers, and full PS09 schema."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from backend.config import ROOT_DIR, redact_secrets

DB_PATH: Path = ROOT_DIR / "tutor.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS objectives (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    paper_text TEXT NOT NULL,
    deadline_day INTEGER NOT NULL,
    hours_per_day REAL NOT NULL,
    current_day INTEGER NOT NULL DEFAULT 0,
    shortfall_hours REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS flags (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS concepts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    pos INTEGER NOT NULL,
    prereqs TEXT NOT NULL DEFAULT '[]',
    importance INTEGER NOT NULL DEFAULT 3,
    hours REAL NOT NULL DEFAULT 2.0,
    due_day INTEGER,
    was_missed INTEGER NOT NULL DEFAULT 0,
    studied_hours REAL NOT NULL DEFAULT 0.0,
    mastery REAL NOT NULL DEFAULT 0.0,
    attempts INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    lesson TEXT,
    quiz TEXT,
    quiz_verified INTEGER NOT NULL DEFAULT 0,
    quiz_flags TEXT NOT NULL DEFAULT '[]',
    prepared_day INTEGER,
    passes INTEGER NOT NULL DEFAULT 0,
    passed_day INTEGER,
    check_quiz TEXT,
    UNIQUE(objective_id, name)
);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    concept TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    snippet TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    open_access INTEGER NOT NULL DEFAULT 1,
    relevance REAL NOT NULL DEFAULT 0.0,
    verified INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    concept TEXT,
    deps TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    due_day INTEGER,
    retries INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 3,
    run_after REAL NOT NULL DEFAULT 0.0,
    completed_day INTEGER,
    on_time INTEGER,
    used_fallback INTEGER NOT NULL DEFAULT 0,
    needed_human INTEGER NOT NULL DEFAULT 0,
    output TEXT,
    error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    run_id INTEGER
);

CREATE TABLE IF NOT EXISTS mastery_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    concept TEXT NOT NULL,
    day INTEGER NOT NULL,
    score REAL NOT NULL,
    passed INTEGER NOT NULL,
    diagnosis TEXT,
    created_at REAL NOT NULL,
    memory_check INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    concept TEXT,
    summary TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    decision_note TEXT,
    created_at REAL NOT NULL,
    resolved_at REAL
);

CREATE TABLE IF NOT EXISTS interventions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS recovery_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER NOT NULL,
    task_id INTEGER,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objective_id INTEGER,
    at TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    category TEXT NOT NULL DEFAULT 'system',
    message TEXT NOT NULL,
    run_id INTEGER
);

CREATE TABLE IF NOT EXISTS digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    weekday INTEGER,
    hour INTEGER NOT NULL,
    minute INTEGER NOT NULL,
    timezone TEXT NOT NULL,
    lookback_days INTEGER NOT NULL,
    max_papers INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    next_run_at REAL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS digest_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    digest_id INTEGER NOT NULL,
    trigger TEXT NOT NULL,
    scheduled_for REAL NOT NULL,
    window_start REAL NOT NULL,
    window_end REAL NOT NULL,
    deadline_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    full_coverage INTEGER NOT NULL DEFAULT 0,
    report TEXT,
    error TEXT,
    started_at REAL NOT NULL,
    finished_at REAL,
    UNIQUE(digest_id, scheduled_for)
);

CREATE TABLE IF NOT EXISTS digest_papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    digest_id INTEGER NOT NULL,
    paper_key TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    abstract TEXT NOT NULL DEFAULT '',
    published TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL,
    relevance REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL,
    summary TEXT,
    summary_kind TEXT,
    UNIQUE(run_id, paper_key)
);
"""

# Digest tasks belong to a run, not a study objective. Real objective ids start at 1.
NO_OBJECTIVE = 0


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(str(DB_PATH), timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("PRAGMA busy_timeout=15000;")
    return con


def init_db() -> None:
    """Create tables if they do not exist, guarding against legacy schema collisions."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = _connect()
    try:
        task_cols = {r[1] for r in con.execute("PRAGMA table_info(tasks)").fetchall()}
        if task_cols and "objective_id" not in task_cols:
            con.close()
            backup = DB_PATH.with_name(f"{DB_PATH.name}.legacy-{int(time.time())}.bak")
            DB_PATH.replace(backup)
            con = _connect()
        con.executescript(SCHEMA)
        # Databases created by earlier versions lack these columns.
        for table, column, definition in (
            ("tasks", "run_id", "INTEGER"),
            ("logs", "run_id", "INTEGER"),
            ("concepts", "was_missed", "INTEGER NOT NULL DEFAULT 0"),
            ("concepts", "studied_hours", "REAL NOT NULL DEFAULT 0.0"),
            ("concepts", "passes", "INTEGER NOT NULL DEFAULT 0"),
            ("concepts", "passed_day", "INTEGER"),
            ("concepts", "check_quiz", "TEXT"),
            ("mastery_events", "memory_check", "INTEGER NOT NULL DEFAULT 0"),
        ):
            columns = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
            if column not in columns:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        con.commit()
    finally:
        con.close()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Open a write transaction: commits on success, rolls everything back on error."""
    con = _connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        with con:
            yield con
    finally:
        con.close()


def query(sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Run a SELECT query and return rows as dicts."""
    con = _connect()
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def query_one(sql: str, args: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    """Run a SELECT query and return the first row or None."""
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql: str, args: tuple[Any, ...] = ()) -> int:
    """Run an INSERT/UPDATE/DELETE statement and return lastrowid."""
    con = _connect()
    try:
        with con:
            cur = con.execute(sql, args)
            return int(cur.lastrowid or 0)
    finally:
        con.close()


def execute_many(statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    """Execute multiple write statements atomically in a single transaction."""
    con = _connect()
    try:
        with con:
            for sql, args in statements:
                con.execute(sql, args)
    finally:
        con.close()


def get_flag(key: str, default: Any = None) -> Any:
    row = query_one("SELECT value FROM flags WHERE key=?", (key,))
    return json.loads(row["value"]) if row else default


def set_flag(key: str, value: Any) -> None:
    execute(
        "INSERT OR REPLACE INTO flags(key, value) VALUES(?, ?)",
        (key, json.dumps(value)),
    )


def pop_flag(key: str, default: Any = None) -> Any:
    """Atomically read and clear a boolean/value flag."""
    con = _connect()
    try:
        with con:
            row = con.execute("SELECT value FROM flags WHERE key=?", (key,)).fetchone()
            if not row:
                return default
            con.execute("DELETE FROM flags WHERE key=?", (key,))
            return json.loads(row["value"])
    finally:
        con.close()


def log(
    message: str,
    objective_id: int | None = None,
    level: str = "info",
    category: str = "system",
    run_id: int | None = None,
) -> None:
    """Append a secret-redacted log line."""
    execute(
        "INSERT INTO logs(objective_id, at, level, category, message, run_id) VALUES(?,?,?,?,?,?)",
        (objective_id, time.strftime("%H:%M:%S"), level, category, redact_secrets(message), run_id),
    )


def record_intervention(objective_id: int, kind: str, reason: str) -> None:
    execute(
        "INSERT INTO interventions(objective_id, kind, reason, created_at) VALUES(?,?,?,?)",
        (objective_id, kind, redact_secrets(reason), time.time()),
    )


def record_recovery(
    objective_id: int,
    kind: str,
    detail: str,
    task_id: int | None = None,
) -> None:
    """Note that a task hit a problem. Whether it recovered depends on how the task ends."""
    execute(
        "INSERT INTO recovery_events(objective_id, task_id, kind, detail, created_at) VALUES(?,?,?,?,?)",
        (objective_id, task_id, kind, redact_secrets(detail), time.time()),
    )


def add_task(
    objective_id: int,
    kind: str,
    concept: str | None = None,
    deps: list[int] | tuple[int, ...] = (),
    due_day: int | None = None,
    max_retries: int = 3,
) -> int:
    now = time.time()
    return execute(
        "INSERT INTO tasks(objective_id, kind, concept, deps, status, due_day, max_retries, "
        "created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (objective_id, kind, concept, json.dumps(list(deps)), "pending", due_day, max_retries, now, now),
    )


def active_objective() -> dict[str, Any] | None:
    """Return the most recently created objective."""
    return query_one("SELECT * FROM objectives ORDER BY id DESC LIMIT 1")


def claim_task(task_id: int) -> bool:
    """Atomically transition a pending task to running; returns True only if claimed."""
    con = _connect()
    try:
        with con:
            cur = con.execute(
                "UPDATE tasks SET status='running', updated_at=? WHERE id=? AND status='pending'",
                (time.time(), task_id),
            )
            return cur.rowcount == 1
    finally:
        con.close()
