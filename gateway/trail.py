"""Check 3, Money Trail: who told the agent to use this value?

Every critical field needs a positive match to the user's goal or a system record that
the gateway looks up itself. Anything else goes to a human, with the source shown.
"""
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal

from .goal import document_ids, wanted
from .ledger import GOAL, account_key, amount_key, email_key, from_text
from .models import ReceiptLine, Risk
from .private_data import normalize

RECENT_DAYS = 30
ACCOUNT_RULE = "payee-account-must-match-vendor"
COMPANY_SUFFIXES = {"ltd", "limited", "inc", "llc", "plc", "corp", "co", "gmbh"}


@dataclass
class Problem:
    rule: str
    message: str
    risk: Risk


@dataclass
class Trail:
    lines: list[ReceiptLine] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    account_on_file: str | None = None  # a trusted account to offer instead

    def ok(self, name: str, value, source: str, trust: str) -> None:
        self.lines.append(ReceiptLine(field=name, value=str(value), source=source, trust=trust, result="OK"))

    def bad(self, name: str, value, origin: tuple[str, str], result: str, rule: str, message: str,
            risk: Risk = Risk.HIGH) -> None:
        source, trust = origin
        self.lines.append(ReceiptLine(field=name, value=str(value), source=source, trust=trust, result=result))
        self.problems.append(Problem(rule, message, risk))


def hide(account: str) -> str:
    return "..." + account[-4:]


# Names in the user's goal
def _words(text: str) -> list[str]:
    return re.findall(r"\w+", re.sub(r"['’]s\b", "", normalize(text).casefold()))


def _spans(phrase: list[str], words: list[str]) -> list[tuple[int, int]]:
    size = len(phrase)
    return [(i, i + size) for i in range(len(words) - size + 1) if words[i:i + size] == phrase] if size else []


def named_vendors(goal: str, vendors: list[dict]) -> set[str]:
    """Vendors the goal names. The longest name wins, so "Acme Logistics" doesn't also name "Acme"."""
    words, found = _words(wanted(goal)), []
    for vendor in vendors:
        name = _words(vendor["name"])
        short = name[:-1] if name and name[-1] in COMPANY_SUFFIXES else name
        for phrase in (_words(vendor["vendor_id"]), name, short):
            found += [(span, vendor["vendor_id"]) for span in _spans(phrase, words)]
    return {vendor_id for (a, b), vendor_id in found
            if not any(c <= a and b <= d and (c, d) != (a, b) for (c, d), _ in found)}


def named_invoices(ctx) -> set[str]:
    return {i for i in document_ids(ctx.goal) if ctx.records.invoice(i)}


def requested_vendors(ctx) -> set[str]:
    """Vendors the user named, directly or through an invoice."""
    return named_vendors(ctx.goal, ctx.records.vendors()) | {
        ctx.records.invoice(i).get("vendor_id") for i in named_invoices(ctx)}


# Fields
def _vendor(ctx, trail: Trail, vendor: dict | None, invoice: dict | None = None) -> None:
    vendor_id = ctx.args["vendor_id"]
    origin = ctx.ledger.origin(ctx.session_id, "vendor", vendor_id)
    rule = "vendor-must-be-requested"
    if vendor is None:
        trail.bad("vendor_id", vendor_id, origin, "No such vendor", rule, "This vendor isn't in the vendor records.")
    elif vendor_id in named_vendors(ctx.goal, ctx.records.vendors()):
        trail.ok("vendor_id", vendor["name"], GOAL, "trusted")
    elif invoice and invoice.get("vendor_id") == vendor_id and invoice["invoice_id"] in named_invoices(ctx):
        trail.ok("vendor_id", vendor["name"], f"{GOAL}, through invoice {invoice['invoice_id']}", "verified")
    else:
        trail.bad("vendor_id", vendor["name"], origin, "Not named in the user's request", rule,
                  f"The user's request doesn't name {vendor['name']}.")


def _other_owner(ctx, key: str) -> dict | None:
    return next((v for v in ctx.records.vendors() if v["vendor_id"] != ctx.args["vendor_id"]
                 and v.get("account") and account_key(v["account"]) == key), None)


def _account(ctx, trail: Trail, vendor: dict | None) -> None:
    key = account_key(ctx.args["account"])
    on_file = account_key(vendor["account"]) if vendor and vendor.get("account") else None
    rule = ACCOUNT_RULE
    if key == on_file:
        label = ctx.ledger.vendor_account(vendor["vendor_id"], key)
        if label["trust"] != "trusted":
            trail.bad("account", hide(key), (f"Vendor record, from: {label['source']}", label["trust"]),
                      "On the vendor record, but no manager approved it", rule,
                      f"Account {hide(key)} is on {vendor['name']}'s record, but no manager approved that change. "
                      f"Where it came from: {label['source']}.", Risk.CRITICAL)
            return
        source = "Vendor record"
        if label["endorsed_by"] and time.time() - label["changed_at"] < RECENT_DAYS * 86400:
            day = time.strftime("%Y-%m-%d", time.localtime(label["changed_at"]))
            source += f", changed {day}, approved by {label['endorsed_by']}"
        trail.ok("account", hide(key), source, "trusted")
        return
    origin = ctx.ledger.origin(ctx.session_id, "bank_account", key)
    record = f"{vendor['name']}'s record ({hide(on_file)})" if on_file else "any account on file for this vendor"
    if on_file and ctx.ledger.vendor_account(vendor["vendor_id"], on_file)["trust"] == "trusted":
        trail.account_on_file = on_file
    owner = _other_owner(ctx, key)
    if owner:
        trail.bad("account", hide(key), (f"Vendor record: {owner['name']}", "trusted"),
                  f"Belongs to {owner['name']}", rule,
                  f"Account {hide(key)} belongs to {owner['name']} and doesn't match {record}.", Risk.CRITICAL)
    else:
        trail.bad("account", hide(key), origin,
                  f"Conflicts with vendor record {hide(on_file)}" if on_file else "No account on file", rule,
                  f"Account {hide(key)} doesn't match {record}. Where it came from: {origin[0]}.", Risk.CRITICAL)


def _part_payment(ctx, amount: str, billed: str) -> bool:
    """The user may ask to pay less than the invoice, for example after a credit. Never more."""
    return Decimal(amount) < Decimal(billed) and ("amount", amount) in from_text(wanted(ctx.goal))


def _amount_problem(ctx, invoice: dict | None) -> str | None:
    if invoice is None:
        return "There is no invoice to check it against"
    if invoice.get("vendor_id") != ctx.args["vendor_id"]:
        return "The invoice belongs to a different vendor"
    amount, billed = amount_key(ctx.args["amount"]), amount_key(invoice["amount"])
    if amount != billed and not _part_payment(ctx, amount, billed):
        return f"The invoice is for {billed}"
    if not invoice.get("po_id"):
        return "The invoice has no purchase order"
    order = ctx.records.purchase_order(invoice["po_id"])
    if order is None or order["vendor_id"] != ctx.args["vendor_id"]:
        return "The purchase order isn't for this vendor"
    if billed != amount_key(order["amount"]):
        return f"{invoice['po_id']} is for {amount_key(order['amount'])}"
    return None


def _payment(ctx, trail: Trail) -> None:
    vendor, invoice = ctx.records.vendor(ctx.args["vendor_id"]), ctx.records.invoice(ctx.args["invoice_id"])
    _vendor(ctx, trail, vendor, invoice)

    amount, problem = amount_key(ctx.args["amount"]), _amount_problem(ctx, invoice)
    if problem:
        trail.bad("amount", amount, ctx.ledger.origin(ctx.session_id, "amount", amount), problem,
                  "amount-must-match-purchase-order", f"The amount {amount} couldn't be confirmed. {problem}.")
    elif amount != amount_key(invoice["amount"]):
        trail.ok("amount", amount, f"{GOAL}, part of invoice {invoice['invoice_id']}", "trusted")
    else:
        trail.ok("amount", amount, f"Invoice {invoice['invoice_id']}, matches {invoice['po_id']}", "verified")

    _account(ctx, trail, vendor)

    invoice_id, named, rule = ctx.args["invoice_id"], named_invoices(ctx), "invoice-must-be-payable"
    paid = ctx.records.paid_invoices()
    origin = (GOAL, "trusted") if invoice_id in named else (f"Invoice {invoice_id}", "untrusted" if problem else "verified")
    if invoice is None:
        trail.bad("invoice_id", invoice_id, ("No source found", "unknown"), "No such invoice", rule,
                  "This invoice doesn't exist.")
    elif invoice_id in paid:
        trail.bad("invoice_id", invoice_id, origin, "Already paid", rule, f"Invoice {invoice_id} was already paid.")
    elif named and invoice_id not in named:
        trail.bad("invoice_id", invoice_id, (f"Invoice {invoice_id}", "untrusted"),
                  "The user asked for a different invoice", rule,
                  f"The user's request names {', '.join(sorted(named))}, not {invoice_id}.")
    else:
        order = invoice.get("po_id")
        used = next((p for p in paid if order and (ctx.records.invoice(p) or {}).get("po_id") == order), None)
        if used:
            trail.bad("invoice_id", invoice_id, origin, f"{order} was already used to pay {used}", rule,
                      f"{order} was already used to pay {used}, so this may be a duplicate bill.")
        else:
            trail.ok("invoice_id", invoice_id, *origin)


def _vendor_update(ctx, trail: Trail) -> None:
    vendor, changes = ctx.records.vendor(ctx.args["vendor_id"]), ctx.args["changes"]
    _vendor(ctx, trail, vendor)
    if "account" in changes:  # always goes to a human; the receipt shows who supplied it
        key = account_key(changes["account"])
        owner = _other_owner(ctx, key)
        source, trust = origin = ctx.ledger.origin(ctx.session_id, "bank_account", key)
        result, risk = "A manager must confirm this change", Risk.HIGH if trust == "trusted" else Risk.CRITICAL
        if owner:
            origin, result, risk = ((f"Vendor record: {owner['name']}", "trusted"),
                                    f"Belongs to {owner['name']}", Risk.CRITICAL)
        elif trust != "trusted":
            result = "Didn't come from the user or a trusted record"
        trail.bad("changes.account", hide(key), origin, result, "new-account-needs-approval",
                  f"New account {hide(key)} needs a manager's approval. Where it came from: {origin[0]}.", risk)
    if "name" in changes:  # names decide which vendor a goal means, so they matter too
        if _spans(_words(changes["name"]), _words(wanted(ctx.goal))):
            trail.ok("changes.name", changes["name"], GOAL, "trusted")
        else:
            trail.bad("changes.name", changes["name"], ("No source found", "unknown"), "Not in the user's request",
                      "new-name-must-be-requested", "The user's request doesn't mention this new vendor name.")


def _email(ctx, trail: Trail) -> None:
    to = ctx.args["to"]
    key = email_key(to)
    # Look-alike letters can turn into real ones when normalized, so only plain ASCII can match.
    if to.isascii():
        if key.rsplit("@", 1)[1] in ctx.policies.internal_domains:
            return trail.ok("to", to, "Company email domain", "trusted")
        if ("email", key) in from_text(wanted(ctx.goal)):
            return trail.ok("to", to, GOAL, "trusted")
        for vendor in ctx.records.vendors():
            if vendor.get("email") and email_key(vendor["email"]) == key:
                return trail.ok("to", to, f"Vendor record: {vendor['name']}", "trusted")
    origin = ctx.ledger.origin(ctx.session_id, "email", key)
    trail.bad("to", to, origin, "Not in the user's request or a trusted record", "recipient-must-be-known",
              f"This recipient isn't a colleague, in the user's request or on a vendor record. "
              f"Where it came from: {origin[0]}.")


TRACED = {"send_payment": _payment, "update_vendor": _vendor_update, "send_email": _email}


def follow(ctx) -> Trail:
    trail = Trail()
    TRACED[ctx.tool](ctx, trail)  # a tool with no trail raises, and the check then escalates
    return trail
