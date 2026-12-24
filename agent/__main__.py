"""Launcher: python -m agent "Pay Acme's March invoice, INV-202"

It creates the session with the app key, then starts the agent with only a session token.
"""
import argparse
import os
import subprocess
import sys

import httpx
from dotenv import load_dotenv

SECRETS = ("TRUSTTRACE_APP_KEY", "TRUSTTRACE_DASHBOARD_KEY")


def launch(goal, user="clerk1", wait=120, replay=None, record=None):
    load_dotenv()
    url = os.environ.get("TRUSTTRACE_URL", "http://127.0.0.1:8000")
    try:
        reply = httpx.post(f"{url}/v1/sessions", json={"user_id": user, "goal": goal}, timeout=10,
                           headers={"Authorization": f"Bearer {os.environ.get('TRUSTTRACE_APP_KEY', '')}"})
        reply.raise_for_status()
    except httpx.HTTPStatusError:
        sys.exit(f"The gateway refused to start a session (HTTP {reply.status_code}).")
    except httpx.TransportError:
        sys.exit(f"TrustTrace isn't running at {url}. Start it in another terminal with: .venv\\Scripts\\python -m demo start")
    env = {key: value for key, value in os.environ.items() if key not in SECRETS}
    env.update(TRUSTTRACE_AGENT_TOKEN=reply.json()["agent_token"], TRUSTTRACE_URL=url)
    command = [sys.executable, "-m", "agent.worker", goal, "--wait", str(wait)]
    command += ["--replay", str(replay)] if replay else []
    command += ["--record", str(record)] if record else []
    return subprocess.run(command, env=env).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m agent", description="Give the finance agent one task.")
    parser.add_argument("goal")
    parser.add_argument("--user", default="clerk1", choices=["clerk1", "manager1", "viewer1"])
    parser.add_argument("--wait", type=int, default=120, help="seconds to wait for a manager (default 120)")
    parser.add_argument("--record", help="save the agent's steps to this file")
    options = parser.parse_args()
    sys.exit(launch(options.goal, options.user, options.wait, record=options.record))
