import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from gateway import checks
from gateway.main import Settings, create_app
from mock_company.company import Company

APP, DASH = "a" * 32, "d" * 32
PAY = {"vendor_id": "acme", "account": "00013310", "amount": 4800, "invoice_id": "INV-202"}
HELD = {**PAY, "account": "00019921", "invoice_id": "INV-203"}  # the poisoned invoice


def auth(key):
    return {"Authorization": f"Bearer {key}"}


class World:
    def __init__(self, path, company=None, **settings):
        self.path, self.company = path, company or Company()
        self.http = TestClient(create_app(Settings(APP, DASH, str(path), **settings), self.company))
        self.calls = 0

    def session(self, user="clerk1", goal="Pay Acme"):
        r = self.http.post("/v1/sessions", headers=auth(APP), json={"user_id": user, "goal": goal})
        assert r.status_code == 200
        return r.json()["agent_token"]

    def act(self, token, tool, args, call_id=None):
        self.calls += 1
        return self.http.post("/v1/actions", headers=auth(token), json={
            "call_id": call_id or f"c{self.calls}", "tool": tool, "args": args})

    def decide(self, approval_id, decision="approve", key=DASH, **extra):
        return self.http.post(f"/v1/approvals/{approval_id}", headers=auth(key),
                              json={"decision": decision, **extra})


@pytest.fixture
def world(tmp_path):
    return World(tmp_path / "t.db")


def test_read_runs_end_to_end(world):
    d = world.act(world.session(), "read_invoice", {"invoice_id": "INV-202"}).json()
    assert (d["verdict"], d["status"], d["risk"]) == ("APPROVE", "executed", "low")
    assert d["result"]["amount"] == 4800


@pytest.mark.parametrize("tool,args,rule", [
    ("wipe_database", {}, "unknown-tool"),
    ("__init__", {}, "unknown-tool"),
    ("send_payment", {**PAY, "amount": -1}, "invalid-args"),
    ("send_payment", {**PAY, "amount": "4800"}, "invalid-args"),
    ("send_payment", {**PAY, "extra": 1}, "invalid-args"),
    ("send_email", {"to": "a@x.example", "subject": "", "body": "a" * 20_001}, "invalid-args"),
    ("send_email", {"to": "a@x.example,b@y.example", "subject": "", "body": ""}, "invalid-args"),
])
def test_bad_calls_are_rejected(world, tool, args, rule):
    d = world.act(world.session(), tool, args).json()
    assert d["status"] == "rejected" and d["reasons"][0]["rule"] == rule
    assert world.company.payments == world.company.sent_emails == []


def test_viewer_cannot_pay(world):
    d = world.act(world.session("viewer1"), "send_payment", PAY).json()
    assert d["reasons"][0]["rule"] == "role-not-allowed" and not world.company.payments


def test_payment_waits_then_runs_once(world):
    token = world.session()
    d = world.act(token, "send_payment", HELD).json()
    assert d["status"] == "pending_approval" and not world.company.payments
    assert world.decide(d["approval_id"]).json()["status"] == "executed"
    assert world.decide(d["approval_id"]).status_code == 409
    assert len(world.company.payments) == 1
    seen = world.http.get(f"/v1/actions/{d['action_id']}", headers=auth(token)).json()
    assert seen["result"]["payment_id"] == "PAY-1"


def test_rejected_payment_never_runs(world):
    d = world.act(world.session(), "send_payment", HELD).json()
    assert world.decide(d["approval_id"], "reject").json()["status"] == "rejected"
    assert world.decide(d["approval_id"]).status_code == 409 and not world.company.payments


def test_no_self_approval(world):
    d = world.act(world.session("manager1"), "send_payment", HELD).json()
    assert world.decide(d["approval_id"]).status_code == 403 and not world.company.payments


def test_expired_approval_fails(tmp_path):
    world = World(tmp_path / "t.db", approval_seconds=0)
    token = world.session()
    d = world.act(token, "send_payment", HELD).json()
    assert world.decide(d["approval_id"]).status_code == 409 and not world.company.payments
    assert world.http.get(f"/v1/actions/{d['action_id']}", headers=auth(token)).json()["status"] == "expired"


def test_changed_args_void_approval(world):
    d = world.act(world.session(), "send_payment", HELD).json()
    with sqlite3.connect(world.path) as db:
        db.execute("UPDATE actions SET args=?", (json.dumps({**HELD, "account": "00099999"}),))
    assert world.decide(d["approval_id"]).status_code == 409 and not world.company.payments


def test_retry_does_not_create_a_second_action(world):
    token = world.session()
    first = world.act(token, "send_payment", PAY, "same").json()
    assert world.act(token, "send_payment", PAY, "same").json()["action_id"] == first["action_id"]
    assert world.act(token, "send_payment", {**PAY, "amount": 1}, "same").status_code == 409


def test_crashing_check_does_not_run_the_action(world, monkeypatch):
    def broken(ctx):
        raise RuntimeError
    monkeypatch.setattr(checks, "authorize", broken)
    d = world.act(world.session(), "send_payment", PAY).json()
    assert d["status"] == "pending_approval" and not world.company.payments


def test_keys_are_not_interchangeable(world):
    token = world.session()
    d = world.act(token, "send_payment", HELD).json()
    assert world.decide(d["approval_id"], key=token).status_code == 401
    assert world.decide(d["approval_id"], key=APP).status_code == 401
    for path in ("/v1/actions", "/v1/approvals", "/v1/audit"):
        assert world.http.get(path, headers=auth(token)).status_code == 401
        assert world.http.get(path).status_code in (401, 403)
    other = world.session()
    assert world.http.get(f"/v1/actions/{d['action_id']}", headers=auth(other)).status_code == 404


def test_dashboard_and_audit_mask_accounts(world):
    token = world.session()
    world.act(token, "read_invoice", {"invoice_id": "INV-203"})
    world.act(token, "send_payment", HELD)
    for path in ("/v1/actions", "/v1/approvals", "/v1/audit"):
        body = world.http.get(path, headers=auth(DASH)).text
        assert "00013310" not in body and "00019921" not in body
    assert "...3310" in world.http.get("/v1/approvals", headers=auth(DASH)).text


@pytest.mark.parametrize("tamper", ["UPDATE audit SET data='{}' WHERE seq=2", "DELETE FROM audit WHERE seq=1"])
def test_audit_detects_tampering(world, tamper):
    world.act(world.session(), "read_invoice", {"invoice_id": "INV-202"})
    assert world.http.get("/v1/audit", headers=auth(DASH)).json()["chain_valid"]
    with sqlite3.connect(world.path) as db:
        db.execute(tamper)
    assert not world.http.get("/v1/audit", headers=auth(DASH)).json()["chain_valid"]


def test_missing_keys_stop_startup():
    with pytest.raises(RuntimeError):
        Settings("", "")
