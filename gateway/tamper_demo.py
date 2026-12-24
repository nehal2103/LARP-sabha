"""Demo: secretly edit one past audit entry, then show that the hash chain notices.

    python -m gateway.tamper_demo path/to/copy.db

This damages the audit log in that file for good, so use a copy or a demo database.
"""
import json
import sqlite3
import sys
from pathlib import Path

from .store import Store


def fail(message: str) -> None:
    raise SystemExit(message)


def tamper(path: str) -> str:
    """Flip the verdict in the latest decision, as someone hiding their tracks might."""
    if not Path(path).is_file():
        fail(f"There is no database file at {path}. Nothing was changed.")
    # Look before opening it as a Store, which would add tables to an unrelated file.
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        row = db.execute("SELECT seq, data FROM audit WHERE event='decision' ORDER BY seq DESC LIMIT 1").fetchone()
    except sqlite3.DatabaseError:
        fail(f"{path} isn't a TrustTrace database. Nothing was changed.")
    finally:
        db.close()
    if row is None:
        fail("The audit log has no decisions to edit yet. Nothing was changed.")
    store = Store(path)
    try:
        if not store.audit_entries()[0]:
            fail("This audit log was already changed. Nothing was changed this time.")
        seq, data = row[0], json.loads(row[1])
        before, after = data["verdict"], "REJECT" if data["verdict"] == "APPROVE" else "APPROVE"
        store.run("UPDATE audit SET data=? WHERE seq=?", json.dumps({**data, "verdict": after}), seq)
        valid, _ = store.audit_entries()
    finally:
        store.db.close()
    return (f"Before: the audit log was valid.\nEdited entry {seq} ({data['tool']}): {before} became {after}.\n"
            f"After: the audit log is {'STILL VALID, which is a bug' if valid else 'NOT valid. The edit was detected.'}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        fail("Give the database file to edit: python -m gateway.tamper_demo path/to/copy.db\n"
             "This damages its audit log for good, so use a copy.")
    print(tamper(sys.argv[1]))
