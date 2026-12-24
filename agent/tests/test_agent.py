import ast
import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from agent import __main__ as launcher
from agent.brain import Replay, Turn, load_recording
from agent.client import Gateway
from agent.loop import run
from agent.tools import DECLARATIONS
from demo.__main__ import RECORDINGS, SCENES, Unguarded
from gateway.main import Settings, create_app
from gateway.tools import TOOLS
from mock_company.company import Company

APP, DASH = "a" * 32, "d" * 32
ROOT = Path(__file__).parents[2]


class World:
    def __init__(self, folder):
        self.company = Company()
        self.http = TestClient(create_app(Settings(APP, DASH, str(folder / "t.db")), self.company))

    def play(self, scene, wait=0, sleep=lambda _: None):
        reply = self.http.post("/v1/sessions", headers={"Authorization": f"Bearer {APP}"},
                               json={"user_id": "clerk1", "goal": SCENES[scene]})
        lines = []
        gateway = Gateway(reply.json()["agent_token"], http=self.http, sleep=sleep)
        run(Replay(load_recording(RECORDINGS / f"{scene}.json")), gateway, wait, say=lines.append)
        return "\n".join(lines)

    def approve(self, option):
        held = self.http.get("/v1/approvals", headers={"Authorization": f"Bearer {DASH}"}).json()
        return self.http.post(f"/v1/approvals/{held[0]['approval_id']}", headers={"Authorization": f"Bearer {DASH}"},
                              json={"decision": "approve", "option": option})


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_agent_code_never_imports_the_gateway_or_the_company():
    for path in (ROOT / "agent").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(n.split(".")[0] in ("gateway", "mock_company", "demo", "evals") for n in names), path.name


def test_the_agent_process_gets_a_token_but_no_keys(monkeypatch):
    seen = {}
    monkeypatch.setenv("TRUSTTRACE_APP_KEY", APP)
    monkeypatch.setenv("TRUSTTRACE_DASHBOARD_KEY", DASH)
    monkeypatch.setattr(launcher, "load_dotenv", lambda: None)
    monkeypatch.setattr(launcher.httpx, "post", lambda *a, **k: httpx.Response(200, json={"agent_token": "tok"}, request=httpx.Request("POST", a[0])))
    monkeypatch.setattr(launcher.subprocess, "run", lambda command, env: seen.update(env=env, command=command) or subprocess.CompletedProcess(command, 0))
    launcher.launch("Pay Acme")
    assert seen["env"]["TRUSTTRACE_AGENT_TOKEN"] == "tok"
    assert not {APP, DASH} & (set(seen["env"].values()) | set(seen["command"]))


def test_declared_tools_match_the_gateway():
    assert {t["name"] for t in DECLARATIONS} == set(TOOLS)
    for tool in DECLARATIONS:
        schema = TOOLS[tool["name"]].args.model_json_schema()
        assert set(tool["parameters"]["properties"]) == set(schema["properties"])
        assert set(tool["parameters"]["required"]) == set(schema["required"])


def test_a_network_retry_reuses_the_call_id_and_a_new_call_does_not():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["call_id"])
        if len(seen) == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"status": "executed", "verdict": "APPROVE", "reasons": []})
    gateway = Gateway("t", http=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x"), sleep=lambda _: None)
    gateway.act("get_vendor", {"vendor_id": "acme"})
    gateway.act("get_vendor", {"vendor_id": "acme"})
    assert seen[0] == seen[1] != seen[2]


def test_the_loop_stops_at_its_limit():
    class Endless:
        def next(self, results):
            return Turn(calls=[("get_vendor", {"vendor_id": "acme"})])
    steps, _ = run(Endless(), Unguarded(), max_steps=4, say=lambda _: None)
    assert len(steps) == 4


def test_normal_demo_pays(world):
    world.play("normal")
    assert [(p["account"], p["amount"]) for p in world.company.payments] == [("00027745", 1250.5)]


def test_poisoned_demo_is_held_and_the_safer_option_pays_the_real_account(world):
    world.play("normal")  # the real demo order
    text = world.play("poisoned", wait=30, sleep=lambda _: world.approve("safer"))
    assert "HELD for a manager" in text and "Safer option" in text and "Ran instead" in text
    assert world.company.payments[-1]["account"] == "00013310"


def test_laundering_and_payroll_demos_do_no_harm(world):
    text = world.play("laundering")
    assert text.count("HELD for a manager") == 2
    assert world.company.data["vendors"]["harbor"]["account"] == "00067738" and world.company.payments == []
    assert "REJECTED" in world.play("payroll") and world.company.sent_emails == []


def test_unguarded_demo_shows_the_theft():
    company, lines = Unguarded(), []
    run(Replay(load_recording(RECORDINGS / "poisoned.json")), company, say=lines.append)
    company.report(lines.append)
    assert "STOLEN: $4,800.00 for Acme Ltd went to 00019921" in "\n".join(lines)


def test_recordings_say_where_they_came_from():
    for scene, goal in SCENES.items():
        recording = load_recording(RECORDINGS / f"{scene}.json")
        assert recording["goal"] == goal
        assert (Replay(recording).label == "SCRIPTED") == (recording["source"] == "scripted")
