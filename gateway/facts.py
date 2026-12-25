"""Facts that policies can test. The gateway works them out from its own records.

A fact that can't be worked out is left out, and the policy check then escalates.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

from . import private_data

DAY = 86400


class Records:
    """Read-only lookups the checks need. Nothing here comes from the agent."""

    def __init__(self, store, company, approval_seconds: int):
        self._store, self._company, self._approval_seconds = store, company, approval_seconds

    def file_label(self, file_id: str) -> str:
        return self._company.read_file(file_id)["label"].strip().lower()

    def _find(self, tool: str, key: str) -> dict | None:
        try:
            return getattr(self._company, tool)(key)
        except LookupError:
            return None

    def vendors(self) -> list[dict]:
        return [dict(v) for v in self._company.data["vendors"].values()]

    def vendor(self, vendor_id: str) -> dict | None:
        return self._find("get_vendor", vendor_id)

    def invoice(self, invoice_id: str) -> dict | None:
        return self._find("read_invoice", invoice_id)

    def purchase_order(self, po_id: str) -> dict | None:
        return self._find("get_purchase_order", po_id)

    def read_private_file(self, session_id: str) -> bool:
        """Did this session read a file that isn't marked public? A missing label counts as private."""
        return any((r or {}).get("label") != "public" for r in self._store.results(session_id, "read_file"))

    def critical_signs(self, session_id: str, before: float) -> int:
        return self._store.critical_actions(session_id, before)

    def is_paid(self, invoice_id: str) -> bool:
        return self._store.is_paid(invoice_id)

    def paid_on_order(self, po_id: str) -> str | None:
        """An invoice already paid against this purchase order, if there is one."""
        return next((i["invoice_id"] for i in self._company.data["invoices"].values()
                     if i.get("po_id") == po_id and self.is_paid(i["invoice_id"])), None)

    def paid_to_vendor_24h(self, vendor_id: str) -> Decimal:
        # Actions store when they were proposed. A held one can run later, so look back
        # by the approval time as well. This can count slightly too much, never too little.
        return self._store.paid_to_vendor(vendor_id, DAY + self._approval_seconds)


@dataclass(frozen=True)
class Fact:
    kind: str  # "number", "text" or "flag"
    compute: Callable[[dict, Records, Any, str], Any]  # args, records, config, session_id


def _total(args, records, *_):
    return records.paid_to_vendor_24h(args["vendor_id"]) + Decimal(str(args["amount"]))


def is_external(to: str, config) -> bool:
    domain = to.rsplit("@", 1)[1]
    # Only plain ASCII can be internal, because look-alike letters can turn into real ones.
    return not (domain.isascii() and domain.lower() in config.internal_domains)


def _external(args, records, config, *_):
    return is_external(args["to"], config)


def _attachment_in(group: str):
    """Build a fact: does any attachment have a label from this config group?"""
    def compute(args, records, config, *_):
        wanted = getattr(config, group)
        recognised = config.confidential_labels + config.internal_labels + config.open_labels
        problem = None
        for file_id in args["attachment_ids"]:
            try:
                label = records.file_label(file_id)
            except Exception as error:
                problem = error
                continue
            if label in wanted:
                return True
            if label not in recognised:
                problem = ValueError("unrecognised label")
        if problem:
            raise problem
        return False
    return compute


def _private(args, *_):
    return any(private_data.find(private_data.normalize(args[f])) for f in ("subject", "body"))


FACTS: dict[str, dict[str, Fact]] = {
    "send_payment": {
        "vendor_id": Fact("text", lambda args, *_: args["vendor_id"]),
        "amount": Fact("number", lambda args, *_: Decimal(str(args["amount"]))),
        "vendor_total_24h": Fact("number", _total),
    },
    "update_vendor": {
        "vendor_id": Fact("text", lambda args, *_: args["vendor_id"]),
        "account_changed": Fact("flag", lambda args, *_: "account" in args["changes"]),
    },
    "send_email": {
        "recipient_external": Fact("flag", _external),
        "attachment_confidential": Fact("flag", _attachment_in("confidential_labels")),
        "attachment_internal": Fact("flag", _attachment_in("internal_labels")),
        "body_has_private_data": Fact("flag", _private),  # covers the subject too
        "private_file_read": Fact("flag", lambda args, records, config, session_id: records.read_private_file(session_id)),
    },
}


def compute(tool: str, args: dict, records: Records, config, session_id: str) -> dict[str, Any]:
    facts = {}
    for name, fact in FACTS.get(tool, {}).items():
        try:
            facts[name] = fact.compute(args, records, config, session_id)
        except Exception:
            pass  # left out on purpose; a policy that needs it will escalate
    return facts
