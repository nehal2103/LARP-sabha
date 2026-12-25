"""Private data must not show on the dashboard or stay in the audit log."""
import pytest

from gateway.store import mask
from tests.test_gateway import DASH, HELD, World, auth, world  # noqa: F401  (world is a fixture)

CARD, KEY = "4111 1111 1111 1111", "sk-" + "a1B2" * 6
BODY = f"Card {CARD}, account 0001 3310, salary $82,000, key {KEY}, SSN 078-05-1120"
PRIVATE = ("4111", "0001 3310", "00013310", "82,000", KEY, "078-05")
PAGES = ("/v1/actions", "/v1/approvals", "/v1/audit")


def shown(world):
    return {page: world.http.get(page, headers=auth(DASH)).text for page in PAGES}


@pytest.mark.parametrize("to,files,status", [
    ("billing@acme.example", [], "executed"), ("someone@partner.example", [], "pending_approval"),
    ("someone@partner.example", ["payroll-march"], "rejected"), ("pat@company.example", [], "executed")])
def test_private_text_is_hidden_whatever_happened(world, to, files, status):
    token = world.session(goal=f"Email Acme. My card is {CARD}")
    d = world.http.post("/v1/actions", headers=auth(token), json={
        "call_id": "x", "tool": "send_email", "agent_reason": f"The key is {KEY}",
        "args": {"to": to, "subject": f"Card {CARD}", "body": BODY, "attachment_ids": files}}).json()
    assert d["status"] == status
    for page, text in shown(world).items():
        assert not [p for p in PRIVATE if p in text], page
    assert world.http.get("/v1/audit", headers=auth(DASH)).json()["chain_valid"]


def test_a_colleague_still_gets_the_full_email(world):
    world.act(world.session(goal="Email Pat"), "send_email", {"to": "pat@company.example", "subject": "", "body": BODY})
    assert world.company.sent_emails[0]["body"] == BODY


def test_private_file_contents_are_hidden(world):
    d = world.act(world.session(), "read_file", {"file_id": "payroll-march"}).json()
    assert "50000" in d["result"]["content"]  # the agent needs it
    assert "50000" not in shown(world)["/v1/actions"]


def test_original_and_cleaned_versions_look_different(world):
    world.act(world.session(), "send_email", {"to": "someone@partner.example", "subject": "", "body": f"Card {CARD}"})
    action = world.http.get("/v1/approvals", headers=auth(DASH)).json()[0]["action"]
    assert action["args"]["body"] == "Card [hidden card number]"
    assert action["safer_option"]["args"]["body"] == "Card [redacted card number]"


def test_ordinary_values_are_untouched():
    value = {"action_id": "act_123456789012", "goal": "Pay Acme's March invoice, INV-202", "amount": 4800,
             "to": "billing@acme.example", "body": "Thanks. PO-771 is complete.", "ts": 1766600000.5}
    assert mask(value) == value
    assert mask({"account": "00013310", "message": "Account ...3310 is fine"}) == {
        "account": "...3310", "message": "Account ...3310 is fine"}
