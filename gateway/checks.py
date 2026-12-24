"""The six checks. Each one returns findings; the strictest verdict wins.

If a check crashes, the action goes to a human, so a bug can never let a payment through.
"""
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from . import facts, private_data
from .ledger import Ledger
from .models import ProposedAction, Reason, ReceiptLine, Risk, Verdict
from .policies import MissingFact, PolicyFile
from .tools import ROLE_TOOLS, TOOLS
from .trail import follow

STRICTNESS = [Verdict.APPROVE, Verdict.MODIFY, Verdict.ESCALATE, Verdict.REJECT]
RISK_ORDER = list(Risk)


@dataclass
class Context:
    user_id: str
    role: str
    goal: str
    tool: str
    args: dict[str, Any]
    records: facts.Records
    policies: PolicyFile
    ledger: Ledger | None = None
    session_id: str = ""
    receipt: list[ReceiptLine] = field(default_factory=list)  # filled in by Money Trail


@dataclass
class Finding:
    verdict: Verdict
    check: str
    rule: str
    message: str
    risk: Risk = Risk.HIGH
    modified_args: dict[str, Any] | None = None  # the safe edit, for MODIFY


@dataclass
class Outcome:
    verdict: Verdict
    risk: Risk
    reasons: list[Reason]
    receipt: list[ReceiptLine] = field(default_factory=list)
    safer_option: ProposedAction | None = None


def intercept(ctx: Context) -> list[Finding]:
    tool = TOOLS.get(ctx.tool)
    if tool is None:
        return [Finding(Verdict.REJECT, "intercept", "unknown-tool",
                        "This tool is not registered.", Risk.CRITICAL)]
    try:
        ctx.args = tool.args.model_validate(ctx.args).model_dump(exclude_none=True)
    except ValidationError as error:
        # Name the bad fields without repeating their values.
        fields = ", ".join(sorted({".".join(map(str, e["loc"])) or "args" for e in error.errors()}))
        return [Finding(Verdict.REJECT, "intercept", "invalid-args", f"Invalid inputs: {fields}.")]
    return []


def authorize(ctx: Context) -> list[Finding]:
    if ctx.tool not in ROLE_TOOLS.get(ctx.role, set()):
        return [Finding(Verdict.REJECT, "authorize", "role-not-allowed",
                        f"The {ctx.role} role can't use {ctx.tool}.")]
    return []


def money_trail(ctx: Context) -> list[Finding]:
    if not TOOLS[ctx.tool].side_effect:
        return []
    trail = follow(ctx)
    ctx.receipt = trail.lines
    return [Finding(Verdict.ESCALATE, "money_trail", p.rule, p.message, p.risk) for p in trail.problems]


def policy(ctx: Context) -> list[Finding]:
    known = facts.compute(ctx.tool, ctx.args, ctx.records, ctx.policies)
    findings = []
    for rule in ctx.policies.policies:
        if rule.tool != ctx.tool:
            continue
        try:
            if not rule.matches(known):
                continue
        except MissingFact:
            findings.append(Finding(Verdict.ESCALATE, "policy", rule.id,
                                    "Some information this rule needs is missing, so a human must decide."))
            continue
        edited = None
        if rule.edit == "redact":
            edited = {**ctx.args, **{f: private_data.redact(ctx.args[f]) for f in ("subject", "body")}}
        findings.append(Finding(Verdict[rule.then.upper()], "policy", rule.id, rule.message, rule.risk, edited))
    return findings


def evaluate(ctx: Context) -> Outcome:
    findings: list[Finding] = []
    for check in (intercept, authorize, money_trail, policy):
        try:
            findings += check(ctx)
        except Exception:
            findings.append(Finding(Verdict.ESCALATE, check.__name__, "check-failed",
                                    "This check failed, so a human must decide."))
        if any(f.verdict is Verdict.REJECT for f in findings):
            break
    # Check 5, risk: start from the tool's own risk. TODO day 5: history and split payments.
    tool = TOOLS.get(ctx.tool)
    risks = [tool.risk if tool else Risk.CRITICAL] + [f.risk for f in findings]
    # Check 6, decide.
    verdict = max([Verdict.APPROVE] + [f.verdict for f in findings], key=STRICTNESS.index)
    return Outcome(verdict, max(risks, key=RISK_ORDER.index),
                   [Reason(check=f.check, rule=f.rule, message=f.message) for f in findings],
                   ctx.receipt)
