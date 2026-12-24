"""The source ledger: where each value came from and how far to trust it.

Entries explain a decision. They never make a value pass by themselves: a critical
field passes only by matching the user's goal or a system record (see trail.py).
"""
import json
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Iterator

from .private_data import EMAIL, normalize

GOAL = "User's request"
DOCUMENTS = {  # tool: (name shown to people, its id argument, starting trust)
    "read_invoice": ("Invoice", "invoice_id", "untrusted"),
    "read_email": ("Email", "email_id", "untrusted"),
    "read_file": ("File", "file_id", "untrusted"),
    "get_purchase_order": ("Purchase order", "po_id", "trusted"),
}
VENDOR_TOOLS = {"get_vendor", "update_vendor"}
OUTSIDE_CHANGE = "Changed outside TrustTrace"

TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{6,34}(?![A-Za-z0-9])")
SPACED_DIGITS = re.compile(r"(?<!\d)\d{1,34}(?:[ -]\d{1,34})+")
AMOUNT = re.compile(r"(?<![\w.,-])[$€£₹]?\s?(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,12}(?:\.\d{1,2})?)(?![\w,-]|\.\d)")


def account_key(value: str) -> str:
    return re.sub(r"[\s-]", "", normalize(value)).upper()


def amount_key(value: Any) -> str:
    return format(Decimal(str(value)).normalize(), "f")


def email_key(value: str) -> str:
    return normalize(value).strip().lower()


def from_text(text: str) -> Iterator[tuple[str, str]]:
    """Accounts, amounts and email addresses in free text, as (type, value)."""
    text = normalize(text)
    for match in TOKEN.finditer(text):
        if sum(c.isdigit() for c in match.group()) >= 4:
            yield "bank_account", account_key(match.group())
    for run in SPACED_DIGITS.finditer(text):
        groups = re.split("[ -]", run.group())
        for i in range(len(groups)):  # "0001 9921" is one account written in parts
            for j in range(i + 2, min(i + 9, len(groups) + 1)):
                joined = "".join(groups[i:j])
                if 6 <= len(joined) <= 34:
                    yield "bank_account", joined
    for match in AMOUNT.finditer(text):
        yield "amount", amount_key(match.group(1).replace(",", ""))
    for match in EMAIL.finditer(text):
        yield "email", email_key(match.group())


def from_record(data: Any, field: str = "") -> Iterator[tuple[str, str]]:
    """The same, from a tool result: named fields first, then any text."""
    if isinstance(data, dict):
        for key, value in data.items():
            yield from from_record(value, key)
    elif isinstance(data, list):
        for value in data:
            yield from from_record(value, field)
    elif isinstance(data, str):
        if field == "vendor_id":
            yield "vendor", data
        elif field == "account":
            yield "bank_account", account_key(data)
        elif not field.endswith("_id"):
            yield from from_text(data)
    elif isinstance(data, (int, float)) and not isinstance(data, bool) and field == "amount":
        try:
            yield "amount", amount_key(data)
        except InvalidOperation:
            pass


class Ledger:
    def __init__(self, store):
        self._store = store

    def _add(self, session_id: str, values, source: str, trust: str, belongs_to: str | None = None,
             derived_from: list[str] | None = None, endorsed_by: str | None = None) -> None:
        for kind, value in dict.fromkeys(values):
            self._store.run(
                "INSERT INTO sources(session_id,type,value,source,trust,belongs_to,derived_from,endorsed_by,"
                "created_at) VALUES(?,?,?,?,?,?,?,?,?)", session_id, kind, value, source, trust, belongs_to,
                json.dumps(derived_from or []), endorsed_by, time.time())

    def record_goal(self, session_id: str, goal: str) -> None:
        self._add(session_id, from_text(goal), GOAL, "trusted")

    def record_result(self, session_id: str, tool: str, args: dict, result: dict) -> None:
        """Label a tool result. Call this before the agent can see it."""
        if tool in DOCUMENTS:
            name, id_field, trust = DOCUMENTS[tool]
            self._add(session_id, from_record(result), f"{name} {args[id_field]}", trust)
        elif tool in VENDOR_TOOLS:
            vendor_id, source = args["vendor_id"], f"Vendor record: {result['name']}"
            self._add(session_id, [("vendor", vendor_id)], source, "trusted", vendor_id)
            if result.get("email"):
                self._add(session_id, [("email", email_key(result["email"]))], source, "trusted", vendor_id)
            if result.get("account"):
                label = self.vendor_account(vendor_id, result["account"])
                self._add(session_id, [("bank_account", account_key(result["account"]))], source, label["trust"],
                          vendor_id, [label["source"]], label["endorsed_by"])

    def origin(self, session_id: str, kind: str, value: str) -> tuple[str, str]:
        """Who supplied this value, as (source, trust). Used to explain, never to approve."""
        row = self._store.one(
            "SELECT source, trust FROM sources WHERE type=? AND value=? AND session_id=? "
            "ORDER BY source=? DESC, trust='trusted', id LIMIT 1", kind, value, session_id, GOAL)
        if row:
            return row["source"], row["trust"]
        row = self._store.one("SELECT source, trust FROM sources WHERE type=? AND value=? AND source!=? "
                              "ORDER BY trust='trusted', id LIMIT 1", kind, value, GOAL)
        if row:
            return f"{row['source']} (earlier session)", row["trust"]
        return "No source found", "unknown"

    # The trust of each vendor's account lasts across sessions.
    def set_baseline(self, vendors: list[dict]) -> None:
        """Trust the accounts on file when TrustTrace first sees a vendor, and only then."""
        for vendor in vendors:
            if vendor.get("account") and not self._store.one(
                    "SELECT 1 FROM vendor_accounts WHERE vendor_id=?", vendor["vendor_id"]):
                self._store.run("INSERT INTO vendor_accounts VALUES(?,?,?,?,?,?)", vendor["vendor_id"],
                                account_key(vendor["account"]), "trusted", "Vendor record", None, None)

    def vendor_account(self, vendor_id: str, account: str) -> dict:
        row = self._store.one("SELECT * FROM vendor_accounts WHERE vendor_id=? AND account=?",
                              vendor_id, account_key(account))
        # An account nobody recorded was put there without going through the gateway.
        return dict(row) if row else {"trust": "untrusted", "source": OUTSIDE_CHANGE,
                                      "endorsed_by": None, "changed_at": None}

    def account_saving(self, session_id: str, vendor_id: str, account: str) -> None:
        """Call before a new account is saved, so a crash midway leaves it untrusted."""
        source, _ = self.origin(session_id, "bank_account", account_key(account))
        self._store.run("INSERT OR IGNORE INTO vendor_accounts VALUES(?,?,?,?,?,?)", vendor_id,
                        account_key(account), "untrusted", source, None, time.time())

    def account_endorsed(self, session_id: str, vendor_id: str, account: str, approver: str) -> None:
        """A manager approved this exact change. Nothing else can make an account trusted."""
        source, _ = self.origin(session_id, "bank_account", account_key(account))
        self._store.run("INSERT OR REPLACE INTO vendor_accounts VALUES(?,?,?,?,?,?)", vendor_id,
                        account_key(account), "trusted", source, approver, time.time())
