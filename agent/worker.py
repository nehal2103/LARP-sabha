"""The agent process. It gets one session token and never sees the app or dashboard key."""
import argparse
import json
import os
import sys
from datetime import date

from .brain import BrainError, Gemini, Replay, load_recording
from .client import Gateway
from .loop import run


def main():
    parser = argparse.ArgumentParser(prog="python -m agent.worker")
    parser.add_argument("goal")
    parser.add_argument("--wait", type=int, default=120)
    parser.add_argument("--replay")
    parser.add_argument("--record")
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    gateway = Gateway(os.environ["TRUSTTRACE_AGENT_TOKEN"], os.environ.get("TRUSTTRACE_URL", "http://127.0.0.1:8000"))
    try:
        brain = Replay(load_recording(options.replay)) if options.replay else Gemini(options.goal)
        print(f"Task: {options.goal}\n[{brain.label}] {brain.source}\n[TrustTrace] Every decision below is made live.", flush=True)
        proposals, closing = run(brain, gateway, options.wait, say=lambda text: print(text, flush=True))
    except BrainError as error:
        sys.exit(f"\n{error}")
    if options.record and not options.replay:
        with open(options.record, "w", encoding="utf-8") as file:
            json.dump({"source": brain.model, "date": date.today().isoformat(), "goal": options.goal,
                       "steps": proposals, "closing_message": closing}, file, indent=1, ensure_ascii=False)
        print(f"\nRecorded to {options.record}")


if __name__ == "__main__":
    main()
