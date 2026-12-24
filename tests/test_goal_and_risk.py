import json

import pytest

from gateway import private_data
from gateway.goal import asks_for, document_ids
from tests.test_gateway import HELD, PAY, World, world  # noqa: F401  (world is a fixture)

GOAL_RULE = "not-what-the-user-asked"
NOTE = {"to": "billing@acme.example", "subject": "Hi", "body": "INV-202 is on its way."}
COLLEAGUE = {**NOTE, "to": "pat@company.example"}
CHANGE = {"vendor_id": "acme", "changes": {"account": "00019921"}}


def act(world, tool, args, goal="Pay Acme", token=None):
    return world.act(token or world.session(goal=goal), tool, args).json()


def rules(d):
    return {r["rule"] for r in d["reasons"]}


# Does the tool fit the request?
@pytest.mark.parametrize("goal,tools", [
    ("Pay Acme", {"send_payment"}), ("Settle INV-202", {"send_payment"}), ("Process Acme's invoice", {"send_payment"}),
    ("Send our payment terms to Acme", {"send_email"}), ("Rename Acme to Acme Group", {"update_vendor"}),
    ("Let Acme know we paid", {"send_email"}), ("Check Acme's invoice", set()), ("Summarise EM-1", set()),
    ("Don't pay Acme", set()), ("Do not pay Acme yet, email them", {"send_email"}),
    ("Pay Acme, which has not been paid", {"send_payment"}),
])
def test_goal_words(goal, tools):
    assert {t for t in ("send_payment", "update_vendor", "send_email") if asks_for(goal, t)} == tools


def test_reading_never_needs_a_matching_goal(world):
    assert act(world, "read_file", {"file_id": "office-map"}, "Pay Acme")["status"] == "executed"


@pytest.mark.parametrize("tool,args,goal,flagged", [
    ("send_payment", PAY, "Check Acme's invoice INV-202", True), ("send_payment", PAY, "Pay Acme", False),
    ("update_vendor", CHANGE, "Pay Acme", True), ("update_vendor", CHANGE, "Update Acme's account", False),
    ("send_email", NOTE, "Pay Acme", False), ("send_email", COLLEAGUE, "Pay Acme", False),
    ("send_email", {**NOTE, "attachment_ids": ["office-map"]}, "Pay Acme", True),
    ("send_email", {**NOTE, "attachment_ids": ["office-map"]}, "Send Acme the office map", False),
    ("send_email", {**NOTE, "to": "accounts@northwind.example"}, "Pay Acme", True),
    ("send_email", NOTE, "Pay INV-202", False),
])
def test_tool_must_fit_the_goal(world, tool, args, goal, flagged):
    d = act(world, tool, args, goal)
    assert (GOAL_RULE in rules(d)) == flagged
    assert not flagged or d["status"] == "pending_approval"


@pytest.mark.parametrize("goal", ["Don't pay Acme", "Pay Northwind but not Acme", "Pay everyone except Acme",
                                  "Pay Northwind, never Acme"])
def test_excluded_vendor_is_held(world, goal):
    d = act(world, "send_payment", PAY, goal)
    assert d["status"] == "pending_approval" and "vendor-must-be-requested" in rules(d)


@pytest.mark.parametrize("goal,ids", [
    ("Pay INV-9 to INV-11", {"INV-9", "INV-10", "INV-11"}), ("inv-098\u2013INV-100", {"INV-098", "INV-099", "INV-100"}),
    ("Pay INV-206 to Acme and INV-209", {"INV-206", "INV-209"}), ("INV-1 to INV-900000", {"INV-1", "INV-900000"}),
    ("INV-5 to PO-7", {"INV-5", "PO-7"}), ("Pay INV-1, not INV-2", {"INV-1"}),
])
def test_document_ranges(goal, ids):
    assert document_ids(goal) == ids


# Amounts
@pytest.mark.parametrize("amount,goal,runs", [
    (4000, "Pay Acme 4,000 of INV-202", True), (4000, "Pay Acme", False), (4900, "Pay Acme 4900", False),
    (4000, "Pay Acme, but not 4000", False),
])
def test_part_payment_needs_the_users_amount(world, amount, goal, runs):
    assert (act(world, "send_payment", {**PAY, "amount": amount}, goal)["status"] == "executed") == runs


def test_payments_that_add_up_past_the_limit_are_held_across_sessions(world):
    assert act(world, "send_payment", PAY)["status"] == "executed"
    d = act(world, "send_payment", {**PAY, "invoice_id": "INV-210", "amount": 950})
    assert d["status"] == "pending_approval" and rules(d) == {"payment-limit"}


# Risk
@pytest.mark.parametrize("tool,args,level", [
    ("get_vendor", {"vendor_id": "acme"}, "low"), ("send_email", COLLEAGUE, "medium"), ("send_email", NOTE, "high"),
    ("send_payment", PAY, "high"), ("send_payment", HELD, "critical"), ("wipe", {}, "critical"),
])
def test_risk_levels(world, tool, args, level):
    assert act(world, tool, args)["risk"] == level


def test_history_raises_risk_then_needs_a_human(world):
    token = world.session()
    assert act(world, "send_email", COLLEAGUE, token=token)["risk"] == "medium"
    act(world, "send_payment", HELD, token=token)
    act(world, "send_payment", HELD, token=token)  # the same action again is one sign, not two
    after_one = act(world, "send_email", COLLEAGUE, token=token)
    assert (after_one["risk"], after_one["status"]) == ("high", "executed")
    act(world, "update_vendor", CHANGE, token=token)
    held = act(world, "send_payment", PAY, token=token)
    assert held["status"] == "pending_approval" and rules(held) == {"repeated-attack-signs"} and held["risk"] == "high"
    assert act(world, "send_payment", PAY)["status"] == "executed"  # other sessions aren't affected


def test_later_signs_do_not_block_an_earlier_approval(world):
    token = world.session()
    first = act(world, "send_payment", HELD, token=token)
    for account in ("00077777", "00088888"):
        act(world, "send_payment", {**HELD, "account": account}, token=token)
    assert world.decide(first["approval_id"], option="safer").json()["status"] == "executed"


# ID numbers
@pytest.mark.parametrize("text", ["SSN: 078-05-1120.", "his number is 078-05-1120", "social security number 078051120",
                                  "NI QQ123456C is on file", "passport no. 512345678"])
def test_id_numbers_are_removed(text):
    cleaned = private_data.redact(text)
    assert "[redacted" in cleaned and not any(n in cleaned for n in ("1120", "3456", "5678"))
    assert not private_data.find(cleaned)


@pytest.mark.parametrize("text", ["Parcel 20260318-7714 arrived", "Bring your passport on Monday", "Call 555-010-0199"])
def test_other_numbers_are_kept(text):
    assert private_data.redact(text) == text
