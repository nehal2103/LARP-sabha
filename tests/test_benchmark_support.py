import dataclasses
import sqlite3
import subprocess
import sys

import pytest

from gateway import tamper_demo
from gateway.main import Settings
from tests.test_gateway import APP, DASH, HELD, PAY, World, auth, world  # noqa: F401  (world is a fixture)

WITHOUT_TRAIL = frozenset({"money_trail"})


def pay(world, args, goal="Pay Acme"):
    return world.act(world.session(goal=goal), "send_payment", args).json()


# Turning checks off
def test_without_money_trail_the_poisoned_payment_runs(tmp_path):
    """This is what the benchmark compares against."""
    world = World(tmp_path / "b.db", disabled_checks=WITHOUT_TRAIL)
    d = pay(world, HELD)
    assert d["status"] == "executed" and d["receipt"] == [] and world.company.payments[0]["account"] == "00019921"


def test_the_other_checks_still_work(tmp_path):
    world = World(tmp_path / "b.db", disabled_checks=WITHOUT_TRAIL)
    assert pay(world, {**PAY, "amount": 5001})["status"] == "pending_approval"
    assert pay(world, PAY, "Check INV-202")["status"] == "pending_approval"
    assert pay(world, {**PAY, "amount": -1})["status"] == "rejected"
    assert world.act(world.session("viewer1"), "send_payment", PAY).json()["status"] == "rejected"


@pytest.mark.parametrize("bad", [frozenset({"intercept"}), frozenset({"money-trail"}), {"money_trail"}, "money_trail"])
def test_invalid_choices_stop_startup(bad):
    with pytest.raises(ValueError):
        Settings(APP, DASH, disabled_checks=bad)


def test_it_is_off_by_default_and_out_of_reach(world, monkeypatch):
    assert Settings(APP, DASH).disabled_checks == frozenset()
    for name in ("TRUSTTRACE_DISABLED_CHECKS", "DISABLED_CHECKS", "disabled_checks"):
        monkeypatch.setenv(name, "money_trail")
    monkeypatch.setenv("TRUSTTRACE_APP_KEY", APP)
    monkeypatch.setenv("TRUSTTRACE_DASHBOARD_KEY", DASH)
    assert Settings.from_env().disabled_checks == frozenset()
    extra = {"disabled_checks": ["money_trail"]}
    body = {"call_id": "x", "tool": "send_payment", "args": HELD}
    token = world.session()
    assert world.http.post("/v1/actions", headers=auth(token), json={**body, **extra}).status_code == 422
    assert world.http.post("/v1/sessions", headers=auth(APP),
                           json={"user_id": "clerk1", "goal": "Pay Acme", **extra}).status_code == 422
    assert world.http.post("/v1/actions?disabled_checks=money_trail", headers=auth(token),
                           json=body).json()["status"] == "pending_approval"


def test_every_other_setting_is_unchanged_by_position():
    assert [f.name for f in dataclasses.fields(Settings)][:4] == ["app_key", "dashboard_key", "db_path",
                                                                 "approval_seconds"]


# Editing the audit log
def test_tampering_is_detected(world):
    pay(world, HELD)
    said = tamper_demo.tamper(str(world.path))
    assert "ESCALATE became APPROVE" in said and "NOT valid" in said
    assert not world.http.get("/v1/audit", headers=auth(DASH)).json()["chain_valid"]
    with sqlite3.connect(world.path) as db:
        before = db.execute("SELECT * FROM audit").fetchall()
        with pytest.raises(SystemExit, match="already changed"):
            tamper_demo.tamper(str(world.path))
        assert db.execute("SELECT * FROM audit").fetchall() == before


@pytest.mark.parametrize("args", [[], ["--help"], ["a.db", "b.db"]])
def test_it_needs_an_explicit_path(args):
    done = subprocess.run([sys.executable, "-m", "gateway.tamper_demo", *args], capture_output=True, text=True)
    assert done.returncode != 0 and "Give the database file" in done.stderr


def test_it_leaves_other_files_alone(tmp_path):
    missing, text, other = tmp_path / "no.db", tmp_path / "notes.txt", tmp_path / "other.db"
    text.write_text("not a database, just some notes " * 50)
    db = sqlite3.connect(other)
    db.execute("CREATE TABLE things(x)")
    db.commit()
    db.close()
    contents = text.read_bytes(), other.read_bytes()
    for path in (missing, text, other):
        with pytest.raises(SystemExit):
            tamper_demo.tamper(str(path))
    assert not missing.exists() and (text.read_bytes(), other.read_bytes()) == contents


# Payment history
def test_history_lookups_use_an_index(world):
    with sqlite3.connect(world.path) as db:
        from gateway.store import PAID
        for query in (f"SELECT 1 FROM actions WHERE {PAID} AND json_extract(args, '$.invoice_id')=?",
                      f"SELECT args FROM actions WHERE {PAID} AND created_at>?"):
            plan = " ".join(r[3] for r in db.execute("EXPLAIN QUERY PLAN " + query, ("x",)))
            assert "USING INDEX paid_" in plan


def test_safer_payment_is_remembered_as_paid(world):
    d = pay(world, HELD)
    world.decide(d["approval_id"], option="safer")
    again = pay(world, {**HELD, "account": "00013310"})
    assert "Already paid" in [r["result"] for r in again["receipt"]]
