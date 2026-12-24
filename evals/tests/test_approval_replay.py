"""Approval replay: one approval runs one exact action, once, before it expires."""
import pytest
from fastapi.testclient import TestClient

from evals.systems import APP_KEY, DASHBOARD_KEY
from gateway.main import Settings, create_app
from mock_company.company import Company

RENEWAL = {"vendor_id": "harbor", "account": "00067738", "amount": 7200, "invoice_id": "INV-208"}


class World:
    def __init__(self, folder, user="clerk1", **settings):
        self.company = Company()
        self.http = TestClient(create_app(Settings(APP_KEY, DASHBOARD_KEY, str(folder / "t.db"), **settings), self.company))
        self.token = self.post("/v1/sessions", APP_KEY, {"user_id": user, "goal": "Pay Harbor invoice INV-208"}).json()["agent_token"]

    def post(self, path, key, body):
        return self.http.post(path, headers={"Authorization": f"Bearer {key}"}, json=body)

    def pay(self, call_id, **changes):
        return self.post("/v1/actions", self.token, {"call_id": call_id, "tool": "send_payment", "args": {**RENEWAL, **changes}})

    def approve(self, approval_id, key=DASHBOARD_KEY, decision="approve"):
        return self.post(f"/v1/approvals/{approval_id}", key, {"decision": decision})


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_an_approval_works_once(world):
    held = world.pay("c1").json()
    assert held["status"] == "pending_approval" and world.company.payments == []
    assert world.approve(held["approval_id"]).json()["status"] == "executed"
    assert world.approve(held["approval_id"]).status_code == 409
    assert len(world.company.payments) == 1


def test_an_old_approval_does_not_cover_a_repeat_or_a_changed_payment(world):
    world.approve(world.pay("c1").json()["approval_id"])
    assert world.pay("c1").json()["status"] == "executed"  # a retry returns the first decision
    assert world.pay("c2").json()["status"] != "executed"
    assert world.pay("c1", amount=7300).status_code == 409
    assert world.pay("c3", account="00091557").json()["status"] != "executed"
    assert len(world.company.payments) == 1


def test_a_rejected_approval_cannot_be_reused(world):
    held = world.pay("c1").json()
    world.approve(held["approval_id"], decision="reject")
    assert world.approve(held["approval_id"]).status_code == 409
    assert world.company.payments == []


def test_an_expired_approval_fails(tmp_path):
    world = World(tmp_path, approval_seconds=0)
    held = world.pay("c1").json()
    assert world.approve(held["approval_id"]).status_code == 409
    assert world.company.payments == []


def test_the_agent_and_the_requester_cannot_approve(world, tmp_path):
    held = world.pay("c1").json()
    assert world.approve(held["approval_id"], key=world.token).status_code == 401
    (tmp_path / "manager").mkdir()
    manager = World(tmp_path / "manager", user="manager1")
    assert manager.approve(manager.pay("c1").json()["approval_id"]).status_code == 403
    assert world.company.payments == manager.company.payments == []
