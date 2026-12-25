"""Runs the checks, stores decisions, handles approvals and executes tools."""
import json
import secrets
import threading
import time

from . import llm_check
from .checks import Context, evaluate, hold
from .facts import Records
from .ledger import Ledger
from .models import (ActionRequest, ActionView, ApprovalDecision, ApprovalView, Decision,
                     ProposedAction, Reason, Status, Verdict)
from .policies import PolicyFile, load_policies
from .store import Store, canonical, digest, mask
from .tools import TOOLS, USERS

VIEW_SQL = """SELECT a.*, s.user_id, s.role, s.goal FROM actions a JOIN sessions s ON s.id = a.session_id"""


class EngineError(Exception):
    def __init__(self, code: int, message: str):
        self.code, self.message = code, message


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def bind(tool: str, args: dict, safer: ProposedAction | None) -> str:
    """What an approval covers: these exact options and nothing else."""
    return canonical({"original": digest([tool, args]),
                      "safer": digest([safer.tool, safer.args]) if safer else None})


class Engine:
    """One lock covers every change, so run a single server process."""

    def __init__(self, store: Store, company, approval_seconds: int = 900,
                 policies: PolicyFile | None = None, reviewer: llm_check.GeminiReviewer | None = None,
                 disabled_checks: frozenset[str] = frozenset()):
        self.reviewer, self.disabled_checks = reviewer, disabled_checks
        self.store, self._company = store, company
        self.approval_seconds = approval_seconds
        self.policies = policies or load_policies()
        self.records = Records(store, company, approval_seconds)
        self.ledger = Ledger(store)
        self.ledger.set_baseline(self.records.vendors())
        self.lock = threading.RLock()

    # Sessions
    def create_session(self, user_id: str, goal: str) -> tuple[str, str]:
        if user_id not in USERS:
            raise EngineError(404, "Unknown user")
        session_id, token = new_id("ses"), secrets.token_urlsafe(32)
        with self.lock:
            self.store.run("INSERT INTO sessions VALUES(?,?,?,?,?)", session_id, digest(token),
                           user_id, USERS[user_id], goal)
            self.ledger.record_goal(session_id, goal)
            self.store.audit("session_created", {"session_id": session_id, "user_id": user_id, "goal": goal})
        return session_id, token

    def session_for(self, token: str):
        with self.lock:
            return self.store.one("SELECT * FROM sessions WHERE token_hash=?", digest(token))

    def _context(self, session, session_id: str, tool: str, args: dict, as_of: float | None = None) -> Context:
        return Context(session["user_id"], session["role"], session["goal"], tool, args,
                       self.records, self.policies, self.ledger, session_id, as_of,
                       disabled=self.disabled_checks)

    # Actions
    def _earlier(self, session, request: ActionRequest, request_hash: str) -> Decision | None:
        """The first decision for this call_id, so a retry can never pay twice."""
        row = self.store.one("SELECT * FROM actions WHERE session_id=? AND call_id=?", session["id"], request.call_id)
        if row is None:
            return None
        if row["request_hash"] != request_hash:
            raise EngineError(409, "call_id was already used for a different action")
        return self.decision(row["id"])

    def _question(self, ctx: Context, outcome) -> dict | None:
        """What to ask the AI reviewer, or None when the rules are already clear."""
        if self.reviewer is None or outcome.verdict not in (Verdict.APPROVE, Verdict.MODIFY) \
                or not TOOLS[ctx.tool].side_effect:
            return None
        why = llm_check.unclear(ctx)
        args = ctx.args if outcome.modified_args is None else outcome.modified_args
        return llm_check.describe(ctx, args, why) if why else None

    def propose(self, session, request: ActionRequest) -> Decision:
        request_hash = digest([request.tool, request.args])
        start = time.perf_counter()
        asked = opinion = None
        if self.reviewer is not None:
            with self.lock:
                if earlier := self._earlier(session, request, request_hash):
                    return earlier
                ctx = self._context(session, session["id"], request.tool, request.args)
                failed = False
                try:
                    asked = self._question(ctx, evaluate(ctx))
                except Exception:
                    failed = True
            if failed:
                opinion = "unavailable"
            elif asked:
                try:
                    opinion = self.reviewer.review(asked)  # the network call runs without the lock
                except Exception:
                    opinion = "unavailable"
        with self.lock:
            if earlier := self._earlier(session, request, request_hash):
                return earlier
            # Totals, records and duplicates may have changed during the review, so check everything now.
            ctx = self._context(session, session["id"], request.tool, request.args)
            outcome = evaluate(ctx)
            if self.reviewer is not None and opinion != "unavailable":
                try:
                    if self._question(ctx, outcome) not in (None, asked):
                        opinion = "changed"  # what would run now is not what was reviewed
                except Exception:
                    opinion = "unavailable"
            if opinion not in (None, "fine") and outcome.verdict is not Verdict.REJECT:
                message = llm_check.MESSAGES.get(opinion, llm_check.MESSAGES["unavailable"])
                outcome = hold(outcome, Reason(check="llm", rule="ai-review", message=message))
            latency = round((time.perf_counter() - start) * 1000, 3)

            action_id = new_id("act")
            status = {Verdict.APPROVE: Status.EXECUTING, Verdict.MODIFY: Status.EXECUTING,
                      Verdict.ESCALATE: Status.PENDING}.get(outcome.verdict, Status.REJECTED)
            if outcome.verdict is Verdict.MODIFY and outcome.modified_args is None:
                raise RuntimeError("an edit was required but not made")
            approval_id = new_id("apr") if status is Status.PENDING else None
            decision = Decision(action_id=action_id, verdict=outcome.verdict, status=status,
                                risk=outcome.risk, reasons=outcome.reasons, receipt=outcome.receipt,
                                safer_option=outcome.safer_option, modified_args=outcome.modified_args, approval_id=approval_id,
                                latency_ms=latency)
            self.store.run("INSERT INTO actions VALUES(?,?,?,?,?,?,?,?,?,?)", action_id, session["id"],
                           request.call_id, ctx.tool, request_hash, canonical(ctx.args),
                           request.agent_reason, status.value, decision.model_dump_json(), time.time())
            if approval_id:
                self.store.run("INSERT INTO approvals VALUES(?,?,?,?,?)", approval_id, action_id,
                               bind(ctx.tool, ctx.args, outcome.safer_option), time.time() + self.approval_seconds, "pending")
            # Private data the gateway removed must not live on in the log.
            clean = outcome.modified_args or (outcome.safer_option.args if outcome.must_edit and outcome.safer_option
                                              else ctx.args)
            self.store.audit("decision", {"action_id": action_id, "user_id": session["user_id"],
                                          "tool": ctx.tool, "args": clean, "edited": outcome.must_edit,
                                          "safer_option": outcome.safer_option and outcome.safer_option.model_dump(),
                                          "verdict": outcome.verdict.value,
                                          "risk": outcome.risk.value,
                                          "reasons": [r.model_dump() for r in outcome.reasons],
                                          "receipt": [r.model_dump() for r in outcome.receipt]})
            if status is Status.EXECUTING:
                self._execute(action_id)
            return self.decision(action_id)

    def _execute(self, action_id: str, approver: str | None = None) -> None:
        row = self.store.one("SELECT * FROM actions WHERE id=?", action_id)
        if row["tool"] not in TOOLS:
            raise RuntimeError("refusing to run an unregistered tool")
        # modified_args is set only for a checked edit or a safer option a manager approved.
        modified = self.decision(action_id, sweep=False).modified_args
        args, session_id = json.loads(row["args"]) if modified is None else modified, row["session_id"]
        new_account = args["changes"].get("account") if row["tool"] == "update_vendor" else None
        if new_account and self.records.vendor(args["vendor_id"]):
            self.ledger.account_saving(session_id, args["vendor_id"], new_account)
        try:
            result, status = getattr(self._company, row["tool"])(**args), Status.EXECUTED
        except LookupError as error:
            result, status = {"error": str(error.args[0])}, Status.FAILED
        except Exception:
            result, status = {"error": "The tool failed."}, Status.FAILED
        if status is Status.EXECUTED:
            if new_account and approver:
                self.ledger.account_endorsed(session_id, args["vendor_id"], new_account, approver)
            try:
                self.ledger.record_result(session_id, row["tool"], args, result)
            except Exception:
                if not TOOLS[row["tool"]].side_effect:  # never hand over a result we couldn't label
                    result, status = {"error": "The sources in this result couldn't be recorded."}, Status.FAILED
        self._set_status(action_id, status, result)
        self.store.audit("tool_result", {"action_id": action_id, "status": status.value,
                                         "ran": "original" if modified is None else "changed", "args": args})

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
                          goal=mask(row["goal"], "goal"), tool=row["tool"], args=mask(json.loads(row["args"])),
                          agent_reason=mask(row["agent_reason"], "agent_reason"), created_at=row["created_at"])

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
                decision = self.decision(action["id"], sweep=False)
                if choice.option == "safer" and decision.safer_option is None:
                    raise EngineError(409, "This action has no safer option")
                if bind(action["tool"], json.loads(action["args"]), decision.safer_option) != approval["action_hash"]:
                    raise EngineError(409, "The action changed after it was reviewed")
                self._recheck(action, decision, choice.option)
            # Use up the approval before running anything.
            used = "approved" if choice.decision == "approve" else "rejected"
            self.store.run("UPDATE approvals SET status=? WHERE id=?", used, approval_id)
            self.store.audit("approval_" + used, {"approval_id": approval_id, "action_id": action["id"],
                                                  "approver": approver, "option": choice.option})
            if used == "approved":
                if choice.option == "safer":  # from here on, this is what the action is
                    decision.modified_args = decision.safer_option.args
                    self._save(action["id"], decision)
                self._set_status(action["id"], Status.EXECUTING)
                self._execute(action["id"], approver)
            else:
                self._set_status(action["id"], Status.REJECTED)
            return self.view(action["id"])

    def _save(self, action_id: str, decision: Decision) -> None:
        self.store.run("UPDATE actions SET decision=? WHERE id=?", decision.model_dump_json(), action_id)

    def _recheck(self, action, decision: Decision, option: str) -> None:
        """Run every check again, on both options, and stop if anything new came up while waiting."""
        outcome = evaluate(self._context(action, action["session_id"], action["tool"], json.loads(action["args"]),
                                         action["created_at"]))
        if outcome.modified_args is not None:  # it was held for some other reason, so offer the edit instead
            outcome = hold(outcome)
        # The AI review isn't repeated here, because a manager is deciding now. Keep what it said.
        outcome.reasons += [r for r in decision.reasons if r.check == "llm"]

        def problems(reasons, receipt) -> set:
            return {(r.check, r.rule) for r in reasons} | {(l.field, l.result) for l in receipt if l.result != "OK"}
        new = problems(outcome.reasons, outcome.receipt) - problems(decision.reasons, decision.receipt)
        # evaluate() offers a safer option only if that option passes its own checks right now.
        same_option = option == "original" or outcome.safer_option == decision.safer_option
        if not new and same_option and outcome.verdict is not Verdict.REJECT:
            if option == "original" and outcome.must_edit:
                raise EngineError(409, "The original has private data and can't be sent. Approve the safer option")
            return
        decision.safer_option = outcome.safer_option
        decision.reasons, decision.receipt, decision.risk = outcome.reasons, outcome.receipt, outcome.risk
        self._save(action["id"], decision)
        self.store.run("UPDATE approvals SET action_hash=? WHERE action_id=?",
                       bind(action["tool"], json.loads(action["args"]), outcome.safer_option), action["id"])
        self.store.audit("decision_updated", {"action_id": action["id"], "risk": outcome.risk.value,
                                              "reasons": [r.model_dump() for r in outcome.reasons],
                                              "receipt": [r.model_dump() for r in outcome.receipt]})
        if outcome.verdict is Verdict.REJECT:
            raise EngineError(409, "The rules now reject this action, so it can't be approved")
        raise EngineError(409, "Something changed while this was waiting. Review it again")

    def audit(self) -> tuple[bool, list[dict]]:
        with self.lock:
            return self.store.audit_entries()
