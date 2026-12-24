import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data_quality.db")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Creates users and uploaded_files tables. Stores NO API keys, secrets, or sessions."""
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploaded_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                rows_before INTEGER NOT NULL DEFAULT 0,
                rows_after INTEGER NOT NULL DEFAULT 0,
                cols INTEGER NOT NULL DEFAULT 0,
                target_col TEXT,
                review_mode TEXT NOT NULL DEFAULT 'human',
                avg_quality_before REAL NOT NULL DEFAULT 0.0,
                avg_quality_after REAL NOT NULL DEFAULT 0.0,
                issues_detected INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'processed',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            )
            """
        )
        conn.commit()


def create_user(username: str, password_hash: str) -> Optional[int]:
    now = datetime.now(timezone.utc).isoformat()
    try:
        with get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                (username, password_hash, now),
            )
            conn.commit()
            return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, created_at FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, username, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return dict(row) if row else None


def record_uploaded_file(
    session_id: str,
    user_id: int,
    original_filename: str,
    stored_filename: str,
    stored_path: str,
    rows_before: int,
    rows_after: int,
    cols: int,
    target_col: Optional[str],
    review_mode: str,
    avg_quality_before: float,
    avg_quality_after: float,
    issues_detected: int,
    status: str = "processed",
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO uploaded_files (
                session_id, user_id, original_filename, stored_filename, stored_path,
                rows_before, rows_after, cols, target_col, review_mode,
                avg_quality_before, avg_quality_after, issues_detected, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                user_id,
                original_filename,
                stored_filename,
                stored_path,
                rows_before,
                rows_after,
                cols,
                target_col,
                review_mode,
                avg_quality_before,
                avg_quality_after,
                issues_detected,
                status,
                now,
            ),
        )
        conn.commit()


def update_uploaded_file_stats(
    session_id: str,
    avg_quality_after: float,
    status: str = "reviewed",
) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE uploaded_files SET avg_quality_after = ?, status = ? WHERE session_id = ?",
            (avg_quality_after, status, session_id),
        )
        conn.commit()


def list_files_for_user(user_id: int) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT session_id, original_filename, stored_filename, rows_before, rows_after,
                   cols, target_col, review_mode, avg_quality_before, avg_quality_after,
                   issues_detected, status, created_at
            FROM uploaded_files
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_file_record(session_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM uploaded_files WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return dict(row) if row else None
