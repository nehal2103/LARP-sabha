"""The six checks. Each one returns findings; the strictest verdict wins.

Checks 3 and 4 are placeholders. Until they are built, every action with side
effects goes to a human, so an unfinished check can never let a payment through.
"""
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from .models import ProposedAction, Reason, ReceiptLine, Risk, Verdict
from .tools import ROLE_TOOLS, TOOLS

STRICTNESS = [Verdict.APPROVE, Verdict.MODIFY, Verdict.ESCALATE, Verdict.REJECT]
RISK_ORDER = list(Risk)


@dataclass
class Context:
    user_id: str
    role: str
    goal: str
    tool: str
    args: dict[str, Any]


@dataclass
class Finding:
    verdict: Verdict
    check: str
    rule: str
    message: str
    risk: Risk = Risk.HIGH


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


def _not_built(ctx: Context, check: str, label: str) -> list[Finding]:
    if not TOOLS[ctx.tool].side_effect:
        return []
    return [Finding(Verdict.ESCALATE, check, "not-built-yet",
                    f"The {label} check isn't built yet, so a human must decide.")]


def money_trail(ctx: Context) -> list[Finding]:
    return _not_built(ctx, "money_trail", "Money Trail")  # TODO day 3


def policy(ctx: Context) -> list[Finding]:
    return _not_built(ctx, "policy", "policy")  # TODO day 2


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
                   [Reason(check=f.check, rule=f.rule, message=f.message) for f in findings])
