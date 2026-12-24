import json
import sqlite3

import pytest

from gateway import checks, private_data
from tests.test_gateway import DASH, HELD, PAY, World, auth, world  # noqa: F401  (world is a fixture)

CARD = "4111 1111 1111 1111"
LEAKY = {"to": "someone@partner.example", "subject": "Hi", "body": f"Card {CARD}"}  # unknown person, private data


def act(world, tool, args, goal="Pay Acme"):
    return world.act(world.session(goal=goal), tool, args).json()


def view(world, action_id):
    return world.http.get(f"/v1/actions/{action_id}", headers=auth(DASH)).json()


def test_all_four_outcomes(world):
    confidential = {"to": "x@partner.example", "subject": "", "body": "", "attachment_ids": ["payroll-march"]}
    seen = [act(world, *call)["verdict"] for call in [
        ("send_payment", PAY), ("send_email", {**LEAKY, "to": "billing@acme.example"}),
        ("send_payment", HELD), ("send_email", confidential)]]
    assert seen == ["APPROVE", "MODIFY", "ESCALATE", "REJECT"]


# Safer payments
def test_safer_payment_runs_exactly_what_was_shown_once(world):
    d = act(world, "send_payment", HELD)
    assert d["safer_option"] == {"tool": "send_payment", "args": {**HELD, "account": "00013310"}}
    done = world.decide(d["approval_id"], option="safer").json()
    assert done["status"] == "executed" and done["modified_args"]["account"] == "...3310"
    assert {k: v for k, v in world.company.payments[0].items() if k != "payment_id"} == d["safer_option"]["args"]
    for option in ("safer", "original"):
        assert world.decide(d["approval_id"], option=option).status_code == 409
    assert len(world.company.payments) == 1
    entries = world.http.get("/v1/audit", headers=auth(DASH)).json()["entries"]
    assert [e["data"]["option"] for e in entries if e["event"] == "approval_approved"] == ["safer"]
    assert entries[-1]["data"]["ran"] == "changed" and entries[-1]["data"]["args"]["account"] == "...3310"


def test_original_still_runs_when_the_manager_chooses_it(world):
    d = act(world, "send_payment", HELD)
    done = world.decide(d["approval_id"]).json()
    assert done["modified_args"] is None and world.company.payments[0]["account"] == "00019921"


def test_no_safer_option_when_something_else_is_wrong(world):
    for args in ({**HELD, "amount": 4799}, {**HELD, "invoice_id": "INV-999"}, {**HELD, "vendor_id": "northwind"}):
        d = act(world, "send_payment", args)
        assert d["safer_option"] is None
        assert world.decide(d["approval_id"], option="safer").status_code == 409
    assert act(world, "update_vendor", {"vendor_id": "acme", "changes": {"account": "00019921"}})["safer_option"] is None
    assert not world.company.payments


def test_a_tainted_account_is_never_offered(world):
    world.company.update_vendor("acme", {"account": "00055555"})
    assert act(world, "send_payment", HELD)["safer_option"] is None


def test_safer_payment_over_the_limit_still_needs_the_manager(world):
    args = {"vendor_id": "harbor", "account": "00019921", "amount": 7200, "invoice_id": "INV-208"}
    d = act(world, "send_payment", args, "Pay Harbor")
    assert "payment-limit" in {r["rule"] for r in d["reasons"]} and d["safer_option"]["args"]["account"] == "00067738"
    assert world.decide(d["approval_id"], option="safer").json()["status"] == "executed"


@pytest.mark.parametrize("option", ["original", "safer"])
def test_changing_the_stored_safer_option_voids_the_approval(world, option):
    d = act(world, "send_payment", HELD)
    with sqlite3.connect(world.path) as db:
        stored = json.loads(db.execute("SELECT decision FROM actions").fetchone()[0])
        stored["safer_option"]["args"]["account"] = "00099999"
        db.execute("UPDATE actions SET decision=?", (json.dumps(stored),))
    assert world.decide(d["approval_id"], option=option).status_code == 409 and not world.company.payments


def test_safer_option_is_checked_again_before_it_runs(world):
    d = act(world, "send_payment", HELD)
    world.company.update_vendor("acme", {"account": "00055555"})  # the record changes while it waits
    assert world.decide(d["approval_id"], option="safer").status_code == 409
    assert view(world, d["action_id"])["safer_option"] is None
    assert world.decide(d["approval_id"], option="safer").status_code == 409 and not world.company.payments


def test_safer_payment_counts_as_paid(world):
    first, second = act(world, "send_payment", HELD), act(world, "send_payment", HELD)
    assert world.decide(first["approval_id"], option="safer").status_code == 200
    assert world.decide(second["approval_id"], option="safer").status_code == 409
    assert len(world.company.payments) == 1


def test_safer_option_does_not_endorse_the_bad_account(world):
    d = act(world, "send_payment", HELD)
    world.decide(d["approval_id"], option="safer")
    again = act(world, "send_payment", {**HELD, "invoice_id": "INV-210", "amount": 950})
    assert again["status"] == "pending_approval"


def test_safer_option_needs_another_manager_and_the_dashboard_key(world):
    own = world.act(world.session("manager1"), "send_payment", HELD).json()
    assert world.decide(own["approval_id"], option="safer").status_code == 403
    d = act(world, "send_payment", HELD)
    assert world.decide(d["approval_id"], key=world.session(), option="safer").status_code == 401
    assert not world.company.payments


def test_accounts_in_the_safer_option_are_masked_on_the_dashboard(world):
    act(world, "send_payment", HELD)
    for path in ("/v1/actions", "/v1/approvals", "/v1/audit"):
        assert "00013310" not in world.http.get(path, headers=auth(DASH)).text


# Redaction
def test_held_email_can_only_go_out_redacted(world):
    d = act(world, "send_email", LEAKY)
    assert d["verdict"] == "ESCALATE" and d["safer_option"]["args"]["body"] == "Card [redacted card number]"
    assert world.decide(d["approval_id"]).status_code == 409 and not world.company.sent_emails
    assert world.decide(d["approval_id"], option="safer").json()["status"] == "executed"
    assert [e["body"] for e in world.company.sent_emails] == ["Card [redacted card number]"]
    assert "4111" not in world.http.get("/v1/audit", headers=auth(DASH)).text


def test_an_edit_that_leaves_private_data_is_rejected(world, monkeypatch):
    monkeypatch.setattr(private_data, "redact", lambda text: text)
    for to in ("billing@acme.example", LEAKY["to"]):
        d = act(world, "send_email", {**LEAKY, "to": to})
        assert d["status"] == "rejected" and "edit-not-safe" in {r["rule"] for r in d["reasons"]}
    assert not world.company.sent_emails


@pytest.mark.parametrize("name", ["money_trail", "policy"])
def test_a_crash_while_checking_the_edit_holds_the_email(world, monkeypatch, name):
    real, calls = getattr(checks, name), []

    def crashes_second_time(ctx):
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError
        return real(ctx)
    crashes_second_time.__name__ = name
    monkeypatch.setattr(checks, name, crashes_second_time)
    d = act(world, "send_email", {**LEAKY, "to": "billing@acme.example"})
    assert d["status"] == "pending_approval" and not world.company.sent_emails


def test_a_crash_while_checking_the_safer_payment_means_no_offer(world, monkeypatch):
    real, calls = checks.policy, []

    def policy(ctx):
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError
        return real(ctx)
    monkeypatch.setattr(checks, "policy", policy)
    d = act(world, "send_payment", HELD)
    assert d["status"] == "pending_approval" and d["safer_option"] is None


def test_retrying_a_redacted_email_sends_it_once(world):
    token, args = world.session(), {**LEAKY, "to": "billing@acme.example"}
    first, again = (world.act(token, "send_email", args, "same").json() for _ in range(2))
    assert first == again and len(world.company.sent_emails) == 1


def test_rejections_suggest_something_safer(world):
    d = act(world, "send_email", {"to": "x@partner.example", "subject": "", "body": "",
                                  "attachment_ids": ["payroll-march"]})
    assert "Safer: send it to a colleague" in d["reasons"][-1]["message"]
