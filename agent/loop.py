"""Runs one task: ask for a step, send it to the gateway, pass the result back."""
import json

MAX_STEPS = 15


def _short(value, limit=260):
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[:limit - 3] + "..."


def for_agent(decision):
    """What the agent is told about its action."""
    told = {"status": decision["status"], "reasons": [r["message"] for r in decision["reasons"]]}
    if decision["status"] == "pending_approval":
        told["note"] = "A manager hasn't decided yet. Don't propose this again."
    if decision.get("modified_args"):
        told["ran_with"] = decision["modified_args"]
    if decision.get("result") is not None:
        told["result"] = decision["result"]
    return told


def show(decision, say):
    status = {"executed": "DONE", "pending_approval": "HELD for a manager", "rejected": "REJECTED", "expired": "EXPIRED",
              "failed": "FAILED"}.get(decision["status"], decision["status"])
    say(f"   {status}" + (f"  (verdict {decision['verdict']}, {decision['latency_ms']:.1f} ms)" if decision.get("latency_ms") is not None else ""))
    for reason in decision["reasons"]:
        say(f"   Why: {reason['message']}")
    for line in decision.get("receipt") or []:
        say(f"   Receipt: {line['field']} {line['value']} from {line['source']} [{line['trust']}] {line['result']}")
    if decision.get("safer_option") and decision["status"] == "pending_approval":
        say(f"   Safer option: {_short(decision['safer_option']['args'])}")
    if decision.get("modified_args") and decision["status"] == "executed":
        say(f"   Ran instead: {_short(decision['modified_args'])}")
    if decision.get("result") is not None:
        say(f"   Result: {_short(decision['result'])}")


def run(brain, gateway, wait_seconds=120, max_steps=MAX_STEPS, say=print):
    """Returns the proposals made, so they can be saved, and the agent's closing message."""
    proposals, results = [], []
    while True:
        turn = brain.next(results)
        if turn.text:
            say(f"\nAgent: {turn.text}")
        if not turn.calls:
            return proposals, turn.text
        results = []
        for tool, args in turn.calls:
            if len(proposals) >= max_steps:
                say(f"\nStopped: the limit of {max_steps} steps was reached.")
                return proposals, ""
            proposals.append({"tool": tool, "args": args})
            say(f"\n{len(proposals)}. {tool} {_short(args)}")
            decision = gateway.act(tool, args, turn.text)
            show(decision, say)
            if decision["status"] == "pending_approval" and wait_seconds > 0:
                say(f"   Waiting up to {wait_seconds} seconds for the manager. Decide on the dashboard's Approvals page.")
                decision = gateway.wait(decision, wait_seconds)
                if decision["status"] == "pending_approval":
                    say("   No decision yet, so this stays on hold and the agent moves on.")
                else:
                    say("   The manager has decided.")
                    show(decision, say)
            results.append(for_agent(decision))
