"""SQLite storage and the hash-chained audit log."""
import hashlib
import json
import re
import sqlite3
import time
from decimal import Decimal
from typing import Any

from .private_data import hide

PAID = "tool='send_payment' AND status IN ('executed','executing')"

FREE_TEXT = {"subject", "body", "goal", "agent_reason", "text", "content"}

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, token_hash TEXT UNIQUE, user_id TEXT, role TEXT, goal TEXT);
CREATE TABLE IF NOT EXISTS actions(
  id TEXT PRIMARY KEY, session_id TEXT, call_id TEXT, tool TEXT, request_hash TEXT,
  args TEXT, agent_reason TEXT, status TEXT, decision TEXT, created_at REAL,
  UNIQUE(session_id, call_id));
CREATE INDEX IF NOT EXISTS paid_invoices ON actions(json_extract(args, '$.invoice_id')) WHERE {PAID};
CREATE INDEX IF NOT EXISTS paid_when ON actions(created_at) WHERE {PAID};
CREATE TABLE IF NOT EXISTS approvals(
  id TEXT PRIMARY KEY, action_id TEXT UNIQUE, action_hash TEXT, expires_at REAL, status TEXT);
CREATE TABLE IF NOT EXISTS audit(
  seq INTEGER PRIMARY KEY, ts REAL, event TEXT, data TEXT, prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS sources(
  id INTEGER PRIMARY KEY, session_id TEXT, type TEXT, value TEXT, source TEXT, trust TEXT,
  belongs_to TEXT, derived_from TEXT, endorsed_by TEXT, created_at REAL);
CREATE INDEX IF NOT EXISTS sources_by_value ON sources(type, value);
CREATE TABLE IF NOT EXISTS vendor_accounts(
  vendor_id TEXT, account TEXT, trust TEXT, source TEXT, endorsed_by TEXT, changed_at REAL,
  PRIMARY KEY(vendor_id, account));
"""


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def mask(value: Any, key: str = "") -> Any:
    """Hide account numbers everywhere, and other private data in text people wrote."""
    if isinstance(value, dict):
        return {k: mask(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v, key) for v in value]
    if isinstance(value, str):
        if key == "account":
            return "..." + value[-4:]
        if key in FREE_TEXT or " " in value:  # not IDs, which can look like numbers
            value = hide(value)
        return re.sub(r"\b[A-Za-z]{0,4}\d{4,}(\d{4})\b", r"...\1", value)
    return value


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def one(self, sql: str, *params) -> sqlite3.Row | None:
        return self.db.execute(sql, params).fetchone()

    def all(self, sql: str, *params) -> list[sqlite3.Row]:
        return self.db.execute(sql, params).fetchall()

    def run(self, sql: str, *params) -> int:
        with self.db:
            return self.db.execute(sql, params).rowcount

    # PAID covers payments that ran, or may have run if the server stopped midway.
    def recent_payments(self, since: float) -> list[dict]:
        """Payments as they were made."""
        return [json.loads(r["args"]) for r in self.all(
            f"SELECT coalesce(json_extract(decision, '$.modified_args'), args) AS args FROM actions "
            f"WHERE {PAID} AND created_at>?", since)]

    def is_paid(self, invoice_id: str) -> bool:
        # A safer option changes only the account, so the original arguments have the right invoice.
        return self.one(f"SELECT 1 FROM actions WHERE {PAID} AND json_extract(args, '$.invoice_id')=? LIMIT 1",
                        invoice_id) is not None

    def results(self, session_id: str, tool: str) -> list:
        return [json.loads(r["decision"])["result"] for r in self.all(
            "SELECT decision FROM actions WHERE session_id=? AND tool=? AND status='executed'", session_id, tool)]

    def critical_actions(self, session_id: str, before: float) -> int:
        """Different actions in this session, up to a time, that were rated critical. Retries count once."""
        return self.one("SELECT count(DISTINCT request_hash) AS n FROM actions WHERE session_id=? AND created_at<? "
                        "AND tool IN ('send_payment','update_vendor','send_email') "
                        "AND json_extract(decision, '$.risk')='critical'", session_id, before)["n"]

    def paid_to_vendor(self, vendor_id: str, seconds: float) -> Decimal:
        return sum((Decimal(str(p["amount"])) for p in self.recent_payments(time.time() - seconds)
                    if p["vendor_id"].strip().lower() == vendor_id.strip().lower()), Decimal(0))

    def audit(self, event: str, data: dict) -> None:
        last = self.one("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1")
        seq, prev = (last["seq"] + 1, last["hash"]) if last else (1, "")
        ts, body = time.time(), canonical(mask(data))
        self.run("INSERT INTO audit VALUES(?,?,?,?,?,?)", seq, ts, event, body, prev,
                 digest([seq, ts, event, body, prev]))

    def audit_entries(self) -> tuple[bool, list[dict]]:
        """Detects edited, reordered or removed entries, except ones cut from the very end."""
        valid, prev, entries = True, "", []
        for i, r in enumerate(self.all("SELECT * FROM audit ORDER BY seq"), 1):
            expected = digest([r["seq"], r["ts"], r["event"], r["data"], r["prev_hash"]])
            valid = valid and r["seq"] == i and r["prev_hash"] == prev and r["hash"] == expected
            prev = r["hash"]
            entries.append(dict(r))
        for entry in entries:
            try:
                entry["data"] = json.loads(entry["data"])
            except ValueError:
                pass  # a tampered row can hold anything; still show it
        return valid, entries
