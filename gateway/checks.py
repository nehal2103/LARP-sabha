"""The six checks. Each one returns findings; the strictest verdict wins.

If a check crashes, the action goes to a human, so a bug can never let a payment through.
"""
import time
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import ValidationError

from . import facts, private_data, risk as risk_rules
from .goal import asks_for
from .ledger import Ledger
from .models import ProposedAction, Reason, ReceiptLine, Risk, Verdict
from .policies import MissingFact, PolicyFile
from .tools import ROLE_TOOLS, TOOLS
from .trail import ACCOUNT_RULE, email_key, follow, requested_vendors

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
    as_of: float | None = None  # when it was proposed; only earlier history counts
    receipt: list[ReceiptLine] = field(default_factory=list)  # filled in by Money Trail
    account_on_file: str | None = None  # set when a payment names the wrong account
    disabled: frozenset[str] = frozenset()  # benchmark only; see Settings.disabled_checks
    earlier_signs: int = 0  # critical actions already seen in this session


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
    tool: str = ""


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
    if not _fits_goal(ctx):
        return [Finding(Verdict.ESCALATE, "authorize", "not-what-the-user-asked",
                        f"The user's request doesn't ask to {ASKED[ctx.tool]}.")]
    return []


ASKED = {"send_payment": "make a payment", "update_vendor": "change a vendor record",
         "send_email": "send this email"}


def _fits_goal(ctx: Context) -> bool:
    if not TOOLS[ctx.tool].side_effect or asks_for(ctx.goal, ctx.tool):
        return True
    if ctx.tool != "send_email" or ctx.args["attachment_ids"]:
        return False
    # A plain note to a colleague, or to a vendor the request is about, is part of normal work.
    if not facts.is_external(ctx.args["to"], ctx.policies):
        return True
    wanted, to = requested_vendors(ctx), ctx.args["to"]
    return to.isascii() and any(email_key(v.get("email") or "") == email_key(to)
                                for v in ctx.records.vendors() if v["vendor_id"] in wanted)


def money_trail(ctx: Context) -> list[Finding]:
    if not TOOLS[ctx.tool].side_effect:
        return []
    trail = follow(ctx)
    ctx.receipt, ctx.account_on_file = trail.lines, trail.account_on_file
    return [Finding(Verdict.ESCALATE, "money_trail", p.rule, p.message, p.risk) for p in trail.problems]


def policy(ctx: Context) -> list[Finding]:
    known = facts.compute(ctx.tool, ctx.args, ctx.records, ctx.policies, ctx.session_id)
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


def risk(ctx: Context) -> list[Finding]:
    """Session history. The levels themselves are explained in risk.py."""
    if not TOOLS[ctx.tool].side_effect:
        return []
    ctx.earlier_signs = ctx.records.critical_signs(ctx.session_id, ctx.as_of or time.time())
    if ctx.earlier_signs < risk_rules.REPEATED:
        return []
    return [Finding(Verdict.ESCALATE, "risk", "repeated-attack-signs",
                    "This session has already shown several signs of an attack, so a human must decide.")]


def _level(ctx: Context, findings: list[Finding]) -> Risk:
    tool = TOOLS.get(ctx.tool)
    if tool is None:
        return Risk.CRITICAL
    try:
        level = risk_rules.starting_level(ctx.tool, tool.risk, ctx.args,
                                          lambda args: facts.is_external(args["to"], ctx.policies))
    except Exception:
        level = tool.risk
    levels = [level] + [f.risk for f in findings] + ([Risk.HIGH] if ctx.earlier_signs else [])
    return max(levels, key=RISK_ORDER.index)


CHECKS = ("intercept", "authorize", "money_trail", "policy", "risk")
CAN_DISABLE = frozenset(CHECKS) - {"intercept"}  # nothing is safe to run without valid inputs


def _run(ctx: Context) -> list[Finding]:
    """Checks 1 to 5. A crash becomes an escalation."""
    findings: list[Finding] = []
    for name in CHECKS:
        if name in ctx.disabled and name in CAN_DISABLE:
            continue
        check = globals()[name]
        try:
            findings += check(ctx)
        except Exception:
            findings.append(Finding(Verdict.ESCALATE, name, "check-failed",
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
    if ctx.account_on_file is None or any(
            f.check in ("authorize", "money_trail") and f.rule != ACCOUNT_RULE for f in findings):
        return None
    safer = replace(ctx, args={**ctx.args, "account": ctx.account_on_file}, receipt=[], account_on_file=None)
    left = _run(safer)
    # The manager may still have to accept a limit, but only one already shown for the original.
    if _strictest(left) is Verdict.REJECT or any(f.check == "money_trail" for f in left) or _keys(left) - _keys(findings):
        return None
    return ProposedAction(tool=ctx.tool, args=safer.args)


def hold(outcome: Outcome, reason: Reason | None = None) -> Outcome:
    """Send an action to a human. This can make a decision stricter, never looser."""
    if outcome.modified_args is not None:  # only the edited version may be approved
        outcome.safer_option = ProposedAction(tool=outcome.tool, args=outcome.modified_args)
        outcome.modified_args = None
    if reason:
        outcome.reasons.append(reason)
    outcome.verdict = max(outcome.verdict, Verdict.ESCALATE, key=STRICTNESS.index)
    outcome.risk = max(outcome.risk, Risk.HIGH, key=RISK_ORDER.index)
    return outcome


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
    # Check 6, decide.
    return Outcome(_strictest(findings), _level(ctx, findings),
                   [Reason(check=f.check, rule=f.rule, message=f.message) for f in findings],
                   ctx.receipt, safer, modified, must_edit, ctx.tool)
