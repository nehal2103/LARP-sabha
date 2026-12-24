"""Runs the checks, stores decisions, handles approvals and executes tools."""
import json
import secrets
import threading
import time

from .checks import Context, evaluate
from .facts import Records
from .models import (ActionRequest, ActionView, ApprovalDecision, ApprovalView, Decision,
                     Status, Verdict)
from .policies import PolicyFile, load_policies
from .store import Store, canonical, digest, mask
from .tools import TOOLS, USERS

VIEW_SQL = """SELECT a.*, s.user_id, s.goal FROM actions a JOIN sessions s ON s.id = a.session_id"""


class EngineError(Exception):
    def __init__(self, code: int, message: str):
        self.code, self.message = code, message


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class Engine:
    """One lock covers every change, so run a single server process."""

    def __init__(self, store: Store, company, approval_seconds: int = 900,
                 policies: PolicyFile | None = None):
        self.store, self._company = store, company
        self.approval_seconds = approval_seconds
        self.policies = policies or load_policies()
        self.records = Records(store, company, approval_seconds)
        self.lock = threading.RLock()

    # Sessions
    def create_session(self, user_id: str, goal: str) -> tuple[str, str]:
        if user_id not in USERS:
            raise EngineError(404, "Unknown user")
        session_id, token = new_id("ses"), secrets.token_urlsafe(32)
        with self.lock:
            self.store.run("INSERT INTO sessions VALUES(?,?,?,?,?)", session_id, digest(token),
                           user_id, USERS[user_id], goal)
            self.store.audit("session_created", {"session_id": session_id, "user_id": user_id, "goal": goal})
        return session_id, token

    def session_for(self, token: str):
        with self.lock:
            return self.store.one("SELECT * FROM sessions WHERE token_hash=?", digest(token))

    # Actions
    def propose(self, session, request: ActionRequest) -> Decision:
        request_hash = digest([request.tool, request.args])
        with self.lock:
            earlier = self.store.one("SELECT * FROM actions WHERE session_id=? AND call_id=?",
                                     session["id"], request.call_id)
            if earlier:  # a retry must never pay twice
                if earlier["request_hash"] != request_hash:
                    raise EngineError(409, "call_id was already used for a different action")
                return self.decision(earlier["id"])

            start = time.perf_counter()
            ctx = Context(session["user_id"], session["role"], session["goal"], request.tool, request.args,
                          self.records, self.policies)
            outcome = evaluate(ctx)
            latency = round((time.perf_counter() - start) * 1000, 3)

            action_id = new_id("act")
            status = {Verdict.APPROVE: Status.EXECUTING, Verdict.ESCALATE: Status.PENDING}.get(
                outcome.verdict, Status.REJECTED)  # MODIFY arrives on day 4; until then it can't run
            approval_id = new_id("apr") if status is Status.PENDING else None
            decision = Decision(action_id=action_id, verdict=outcome.verdict, status=status,
                                risk=outcome.risk, reasons=outcome.reasons, receipt=outcome.receipt,
                                safer_option=outcome.safer_option, approval_id=approval_id,
                                latency_ms=latency)
            self.store.run("INSERT INTO actions VALUES(?,?,?,?,?,?,?,?,?,?)", action_id, session["id"],
                           request.call_id, ctx.tool, request_hash, canonical(ctx.args),
                           request.agent_reason, status.value, decision.model_dump_json(), time.time())
            if approval_id:
                self.store.run("INSERT INTO approvals VALUES(?,?,?,?,?)", approval_id, action_id,
                               digest([ctx.tool, ctx.args]), time.time() + self.approval_seconds, "pending")
            self.store.audit("decision", {"action_id": action_id, "user_id": session["user_id"],
                                          "tool": ctx.tool, "args": ctx.args, "verdict": outcome.verdict.value,
                                          "risk": outcome.risk.value,
                                          "reasons": [r.model_dump() for r in outcome.reasons]})
            if status is Status.EXECUTING:
                self._execute(action_id)
            return self.decision(action_id)

    def _execute(self, action_id: str) -> None:
        row = self.store.one("SELECT * FROM actions WHERE id=?", action_id)
        if row["tool"] not in TOOLS:
            raise RuntimeError("refusing to run an unregistered tool")
        try:
            result, status = getattr(self._company, row["tool"])(**json.loads(row["args"])), Status.EXECUTED
        except LookupError as error:
            result, status = {"error": str(error.args[0])}, Status.FAILED
        except Exception:
            result, status = {"error": "The tool failed."}, Status.FAILED
        self._set_status(action_id, status, result)
        self.store.audit("tool_result", {"action_id": action_id, "status": status.value})

    def _set_status(self, action_id: str, status: Status, result=None) -> None:
        decision = self.decision(action_id, sweep=False)
        decision.status, decision.result = status, result
        self.store.run("UPDATE actions SET status=?, decision=? WHERE id=?", status.value,
                       decision.model_dump_json(), action_id)

    def decision(self, action_id: str, session_id: str | None = None, sweep: bool = True) -> Decision:
        with self.lock:
            if sweep:
                self._expire()
            row = self.store.one("SELECT * FROM actions WHERE id=?", action_id)
        if row is None or (session_id and row["session_id"] != session_id):
            raise EngineError(404, "Action not found")
        return Decision.model_validate_json(row["decision"])

    # Dashboard views
    def _view(self, row) -> ActionView:
        data = mask(json.loads(row["decision"]))
        return ActionView(**data, session_id=row["session_id"], user_id=row["user_id"],
                          goal=mask(row["goal"]), tool=row["tool"], args=mask(json.loads(row["args"])),
                          agent_reason=mask(row["agent_reason"]), created_at=row["created_at"])

    def view(self, action_id: str) -> ActionView:
        with self.lock:
            self._expire()
            row = self.store.one(VIEW_SQL + " WHERE a.id=?", action_id)
        if row is None:
            raise EngineError(404, "Action not found")
        return self._view(row)

    def recent(self, limit: int) -> list[ActionView]:
        with self.lock:
            self._expire()
            return [self._view(r) for r in self.store.all(
                VIEW_SQL + " ORDER BY a.created_at DESC LIMIT ?", limit)]

    # Approvals
    def _expire(self) -> None:
        for row in self.store.all("SELECT * FROM approvals WHERE status='pending' AND expires_at<=?", time.time()):
            self.store.run("UPDATE approvals SET status='expired' WHERE id=?", row["id"])
            self._set_status(row["action_id"], Status.EXPIRED)
            self.store.audit("approval_expired", {"approval_id": row["id"], "action_id": row["action_id"]})

    def pending(self) -> list[ApprovalView]:
        with self.lock:
            self._expire()
            return [ApprovalView(approval_id=r["id"], expires_at=r["expires_at"], action=self.view(r["action_id"]))
                    for r in self.store.all("SELECT * FROM approvals WHERE status='pending' ORDER BY expires_at")]

    def resolve(self, approval_id: str, approver: str, choice: ApprovalDecision) -> ActionView:
        with self.lock:
            self._expire()
            approval = self.store.one("SELECT * FROM approvals WHERE id=?", approval_id)
            if approval is None:
                raise EngineError(404, "Approval not found")
            if approval["status"] != "pending":
                raise EngineError(409, f"This approval is already {approval['status']}")
            action = self.store.one(VIEW_SQL + " WHERE a.id=?", approval["action_id"])
            if USERS.get(approver) != "manager":
                raise EngineError(403, "Only a manager can decide")
            if action["user_id"] == approver:
                raise EngineError(403, "You can't decide on your own request")
            if choice.decision == "approve":
                if choice.option == "safer":
                    raise EngineError(409, "Safer options aren't available yet")  # TODO day 4
                if digest([action["tool"], json.loads(action["args"])]) != approval["action_hash"]:
                    raise EngineError(409, "The action changed after it was reviewed")
            # Use up the approval before running anything.
            used = "approved" if choice.decision == "approve" else "rejected"
            self.store.run("UPDATE approvals SET status=? WHERE id=?", used, approval_id)
            self.store.audit("approval_" + used, {"approval_id": approval_id, "action_id": action["id"],
                                                  "approver": approver, "option": choice.option})
            if used == "approved":
                self._set_status(action["id"], Status.EXECUTING)
                self._execute(action["id"])
            else:
                self._set_status(action["id"], Status.REJECTED)
            return self.view(action["id"])

    def audit(self) -> tuple[bool, list[dict]]:
        with self.lock:
            return self.store.audit_entries()
