"""The six checks. Each one returns findings; the strictest verdict wins.

If a check crashes, the action goes to a human, so a bug can never let a payment through.
"""
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import ValidationError

from . import facts, private_data
from .ledger import Ledger
from .models import ProposedAction, Reason, ReceiptLine, Risk, Verdict
from .policies import MissingFact, PolicyFile
from .tools import ROLE_TOOLS, TOOLS
from .trail import ACCOUNT_RULE, follow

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
    account_on_file: str | None = None  # set when a payment names the wrong account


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
    modified_args: dict[str, Any] | None = None
    must_edit: bool = False  # the original may never run, even with approval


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
                        f"The {ctx.role} role can't use {ctx.tool}. Safer: ask someone whose role allows it.")]
    return []


def money_trail(ctx: Context) -> list[Finding]:
    if not TOOLS[ctx.tool].side_effect:
        return []
    trail = follow(ctx)
    ctx.receipt, ctx.account_on_file = trail.lines, trail.account_on_file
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
        findings.append(Finding(Verdict[rule.then.upper()], "policy", rule.id,
                                " ".join(filter(None, [rule.message, rule.suggestion])), rule.risk, edited))
    return findings


def _run(ctx: Context) -> list[Finding]:
    """Checks 1 to 4. A crash becomes an escalation."""
    findings: list[Finding] = []
    for check in (intercept, authorize, money_trail, policy):
        try:
            findings += check(ctx)
        except Exception:
            findings.append(Finding(Verdict.ESCALATE, check.__name__, "check-failed",
                                    "This check failed, so a human must decide."))
        if any(f.verdict is Verdict.REJECT for f in findings):
            break
    return findings


def _strictest(findings: list[Finding]) -> Verdict:
    return max([Verdict.APPROVE] + [f.verdict for f in findings], key=STRICTNESS.index)


def _keys(findings: list[Finding]) -> set[tuple[str, str]]:
    return {(f.check, f.rule) for f in findings}


def _safer_payment(ctx: Context, findings: list[Finding]) -> ProposedAction | None:
    """The same payment to the account on file, offered only when nothing else is wrong with its values."""
    if ctx.account_on_file is None or any(f.check == "money_trail" and f.rule != ACCOUNT_RULE for f in findings):
        return None
    safer = replace(ctx, args={**ctx.args, "account": ctx.account_on_file}, receipt=[], account_on_file=None)
    left = _run(safer)
    # The manager may still have to accept a limit, but only one already shown for the original.
    if _strictest(left) is Verdict.REJECT or any(f.check == "money_trail" for f in left) or _keys(left) - _keys(findings):
        return None
    return ProposedAction(tool=ctx.tool, args=safer.args)


def evaluate(ctx: Context) -> Outcome:
    findings = _run(ctx)
    edited = next((f.modified_args for f in findings if f.modified_args is not None), None)
    safer = modified = None
    must_edit = False
    if _strictest(findings) is not Verdict.REJECT:
        if edited is not None:
            must_edit = True
            again = replace(ctx, args=edited, receipt=[])
            left = _run(again)  # one round only, so it can't loop
            if any(f.verdict in (Verdict.MODIFY, Verdict.REJECT) for f in left):
                left = [Finding(Verdict.REJECT, "policy", "edit-not-safe",
                                "The email still breaks a rule after private data was removed. "
                                "Safer: write it again without the private data.")]
            findings += [f for f in left if (f.check, f.rule) not in _keys(findings)]
            ctx.receipt = again.receipt
            if _strictest(findings) is Verdict.MODIFY:
                modified = again.args
            elif _strictest(findings) is Verdict.ESCALATE:
                safer = ProposedAction(tool=ctx.tool, args=again.args)
        else:
            safer = _safer_payment(ctx, findings)
    # Check 5, risk: start from the tool's own risk. TODO step 4: history and split payments.
    tool = TOOLS.get(ctx.tool)
    risks = [tool.risk if tool else Risk.CRITICAL] + [f.risk for f in findings]
    # Check 6, decide.
    return Outcome(_strictest(findings), max(risks, key=RISK_ORDER.index),
                   [Reason(check=f.check, rule=f.rule, message=f.message) for f in findings],
                   ctx.receipt, safer, modified, must_edit)
