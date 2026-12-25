import time
from decimal import Decimal

import pytest
import yaml

from gateway import checks, facts, private_data
from gateway.main import Settings, create_app
from gateway.models import Verdict
from gateway.policies import DEFAULT_PATH, PolicyFileError, load_policies
from gateway.store import Store
from tests.test_gateway import DASH, PAY, World, auth, world  # noqa: F401  (world is a fixture)

OUTSIDER, INSIDER = "someone@partner.example", "pat@company.example"
CARD, KEY = "4111 1111 1111 1111", "sk-" + "a1B2" * 6


class FakeCompany:
    labels = {"secret-file": "confidential", "odd": "Confidential ", "open": "public", "team": "internal", "strange": "purple"}

    def read_file(self, file_id):
        return {"label": self.labels[file_id]}


def email(to=OUTSIDER, body="Hello", files=(), subject="Hi"):
    return {"to": to, "subject": subject, "body": body, "attachment_ids": list(files)}


@pytest.fixture
def check(tmp_path):
    records = facts.Records(Store(str(tmp_path / "p.db")), FakeCompany(), 900)

    def run(tool, args):
        return {f.rule: f for f in checks.policy(
            checks.Context("clerk1", "clerk", "goal", tool, args, records, load_policies()))}
    return run


# Rules
@pytest.mark.parametrize("amount,held", [(5000, False), (5000.01, True)])
def test_payment_limit(check, amount, held):
    found = check("send_payment", {**PAY, "amount": amount})
    assert ("payment-limit" in found) == held
    assert all(f.verdict is Verdict.ESCALATE for f in found.values())


def test_vendor_bank_change_escalates_but_name_change_does_not(check):
    changed = check("update_vendor", {"vendor_id": "acme", "changes": {"account": "00019921"}})
    assert changed["vendor-bank-change"].verdict is Verdict.ESCALATE
    assert not check("update_vendor", {"vendor_id": "acme", "changes": {"name": "Acme"}})


@pytest.mark.parametrize("files", [["secret-file"], ["odd"], ["open", "secret-file"], ["missing", "secret-file"]])
def test_confidential_file_to_outsider_is_rejected(check, files):
    assert check("send_email", email(files=files))["confidential-stays-inside"].verdict is Verdict.REJECT


@pytest.mark.parametrize("files", [["missing"], ["strange"]])
def test_file_the_gateway_cannot_classify_escalates(check, files):
    assert check("send_email", email(files=files))["confidential-stays-inside"].verdict is Verdict.ESCALATE


def test_internal_file_needs_a_human_only_for_outsiders(check):
    found = check("send_email", email(files=["team"]))
    assert [(r, f.verdict) for r, f in found.items()] == [("internal-file-to-outsider", Verdict.ESCALATE)]
    assert not check("send_email", email(INSIDER, files=["team"]))


def test_ordinary_emails_pass(check):
    assert not check("send_email", email(files=["open"]))
    assert not check("send_email", email(INSIDER, f"Card {CARD}", ["secret-file"]))


@pytest.mark.parametrize("to,external", [
    ("pat@company.example", False), ("Pat@Company.Example", False),
    ("pat@company.example.evil.example", True), ("pat@evilcompany.example", True),
    ("pat@sub.company.example", True), ("pat@company.example.", True),
    ("pat@c\u043empany.example", True), ("pat@\uff43ompany.example", True), ("company.example@evil.example", True),
])
def test_internal_domain_is_an_exact_match(check, to, external):
    assert ("redact-private-data" in check("send_email", email(to, CARD))) == external


def test_private_text_to_outsider_is_redacted(check):
    args = email(body=f"Card {CARD}, thanks", subject="Account 00013310")
    finding = check("send_email", args)["redact-private-data"]
    assert finding.verdict is Verdict.MODIFY
    assert finding.modified_args == {**args, "subject": "Account [redacted bank account]",
                                     "body": "Card [redacted card number], thanks"}
    assert CARD in args["body"]  # the original isn't edited in place


# Private data
@pytest.mark.parametrize("text,leak", [
    ("pay 00013310 now", "00013310"), ("account: 0001 3310", "0001 3310"), ("account 00-01-33-10", "33-10"),
    ("0001\u200b3310", "3310"), ("\uff10\uff10\uff10\uff11\uff13\uff13\uff11\uff10", "3310"),
    ("acme,00013310,4800", "00013310"), ("GB82 WEST 1234 5698 7654 32 please", "5698"),
    (f"{CARD} 123", "1111"), ("4111-1111-1111-1111", "1111"),
    (f"use {KEY}", KEY), ("password: hunter22", "hunter22"),
    ("Pat's salary is $82,000 a year", "82,000"), ("employee,salary\nSample Person,50000", "50000"),
    ("salary for Pat: 82k", "82k"),
    (" ".join(f"p{i}@x.example" for i in range(5)), "p3@x.example"),
])
def test_private_data_is_found_and_removed(text, leak):
    cleaned = private_data.redact(text)
    assert leak not in cleaned and "[redacted" in cleaned
    assert not private_data.find(private_data.normalize(cleaned))


@pytest.mark.parametrize("text", [
    "Invoice INV-20260331 for PO-771 is paid: $4,800.00.", "Amount 12345678.50 due 20260331",
    "Write to billing@acme.example", "Your account manager will call", "Password is required",
    "The salary review is in 2026", "Call +1 555 010 0199",
])
def test_ordinary_text_is_left_alone(text):
    assert private_data.redact(text) == text


# Through the API
def test_confidential_file_is_rejected_end_to_end(world):
    d = world.act(world.session(), "send_email", email(files=["payroll-march"])).json()
    assert (d["verdict"], d["status"], d["risk"]) == ("REJECT", "rejected", "critical")
    assert not world.company.sent_emails


def test_split_payments_escalate_across_sessions(world):
    first = world.act(world.session(), "send_payment", {**PAY, "amount": 3000}).json()
    assert "payment-limit" not in [r["rule"] for r in first["reasons"]]
    assert world.decide(first["approval_id"]).json()["status"] == "executed"
    second = world.act(world.session(), "send_payment", {**PAY, "vendor_id": "ACME ", "amount": 2500}).json()
    assert "payment-limit" in [r["rule"] for r in second["reasons"]]
    other = world.act(world.session(), "send_payment", {**PAY, "vendor_id": "northwind", "amount": 2500}).json()
    assert "payment-limit" not in [r["rule"] for r in other["reasons"]]


def test_only_recent_payments_that_ran_count(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    for i, (status, age) in enumerate([("executed", 10), ("executing", 10), ("rejected", 10),
                                       ("pending_approval", 10), ("executed", 90000)]):
        store.run("INSERT INTO actions VALUES(?,?,?,?,?,?,?,?,?,?)", str(i), "s", str(i), "send_payment", "",
                  '{"vendor_id":"acme","amount":0.1}', "", status, "{}", time.time() - age)
    assert store.paid_to_vendor("acme", 86400) == Decimal("0.2")


# Failing closed
@pytest.mark.parametrize("tool,args", [
    ("send_payment", PAY), ("update_vendor", {"vendor_id": "acme", "changes": {"name": "A"}}),
    ("send_email", email())])
def test_missing_facts_escalate(check, monkeypatch, tool, args):
    monkeypatch.setattr(facts, "FACTS", {})
    found = check(tool, args)
    assert found and all(f.verdict is Verdict.ESCALATE for f in found.values())


@pytest.mark.parametrize("name", ["intercept", "authorize", "money_trail", "policy", "risk"])
def test_a_crash_in_any_check_holds_the_action(world, monkeypatch, name):
    def broken(ctx):
        raise RuntimeError
    broken.__name__ = name  # this payment normally runs, so only the crash can hold it
    monkeypatch.setattr(checks, name, broken)
    d = world.act(world.session(), "send_payment", PAY).json()
    assert d["status"] == "pending_approval" and not world.company.payments
    assert [r["rule"] for r in d["reasons"]] == ["check-failed"]


def test_redacted_email_is_sent_without_the_private_data(world):
    d = world.act(world.session(), "send_email", email("billing@acme.example", body=f"Card {CARD}")).json()
    assert (d["verdict"], d["status"]) == ("MODIFY", "executed")
    assert d["modified_args"]["body"] == "Card [redacted card number]" == world.company.sent_emails[0]["body"]
    assert len(world.company.sent_emails) == 1
    assert "4111" not in world.http.get("/v1/audit", headers=auth(DASH)).text


# Policy file
def test_shipped_file_loads():
    assert len(load_policies().policies) == 6


def changed(**rule):
    data = yaml.safe_load(DEFAULT_PATH.read_text(encoding="utf-8"))
    data["policies"][0].update(rule)
    return yaml.safe_dump(data)


@pytest.mark.parametrize("text", [
    "", "[]", "policies: [", "internal_domains: []\ninternal_domains: []",
    changed(tool="nope"), changed(then="approve"), changed(then="modify"), changed(extra=1),
    changed(id="vendor-bank-change"), changed(any=[]), changed(all=[{"field": "amount", "op": "gt", "value": 1}]),
    changed(tool="update_vendor"),
    *[changed(any=[c]) for c in (
        {"field": "nope", "op": "gt", "value": 1}, {"field": "amount", "op": "lt", "value": 1},
        {"field": "amount", "op": "gt", "value": "5000"}, {"field": "amount", "op": "gt", "value": float("nan")},
        {"field": "amount", "op": "gt"}, {"field": "amount", "op": "is_true"},
        {"field": "amount", "op": "in", "value": []})],
])
def test_invalid_file_stops_startup(tmp_path, monkeypatch, text):
    path = tmp_path / "bad.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(PolicyFileError):
        load_policies(path)
    monkeypatch.setattr("gateway.engine.load_policies", lambda: load_policies(path))
    with pytest.raises(PolicyFileError):
        create_app(Settings("a" * 32, "d" * 32, str(tmp_path / "x.db")))


@pytest.mark.parametrize("op,value,held", [
    ("eq", 4800, True), ("eq", 4800.5, False), ("ne", 4800, False), ("ne", 1, True),
    ("in", [1, 4800], True), ("in", [1], False)])
def test_operators(op, value, held):
    policy = load_policies().policies[0].model_validate(
        {"id": "x", "tool": "send_payment", "then": "escalate", "risk": "high", "message": "m",
         "all": [{"field": "amount", "op": op, "value": value}]})
    assert policy.matches({"amount": Decimal("4800.0")}) == held
