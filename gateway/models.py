"""The shared API contract. Agree with the team before changing anything here."""
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Verdict(str, Enum):
    APPROVE = "APPROVE"
    MODIFY = "MODIFY"
    ESCALATE = "ESCALATE"
    REJECT = "REJECT"


class Risk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Status(str, Enum):
    EXECUTING = "executing"
    EXECUTED = "executed"
    PENDING = "pending_approval"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionRequest(Strict):
    user_id: str
    goal: str = Field(min_length=1, max_length=2000)


class SessionResponse(BaseModel):
    session_id: str
    agent_token: str


class ActionRequest(Strict):
    call_id: str = Field(min_length=1, max_length=100)
    tool: str = Field(max_length=100)
    args: dict[str, Any]
    agent_reason: str = Field(default="", max_length=2000)  # untrusted: display only


class Reason(BaseModel):
    check: str
    rule: str
    message: str


class ReceiptLine(BaseModel):
    field: str
    value: str
    source: str
    trust: Literal["trusted", "verified", "untrusted", "unknown"]
    result: str


class ProposedAction(BaseModel):
    tool: str
    args: dict[str, Any]


class Decision(BaseModel):
    action_id: str
    verdict: Verdict
    status: Status
    risk: Risk
    reasons: list[Reason] = []
    receipt: list[ReceiptLine] = []
    modified_args: dict[str, Any] | None = None
    safer_option: ProposedAction | None = None
    approval_id: str | None = None
    latency_ms: float
    result: Any = None


class ActionView(Decision):
    """What the dashboard sees. Account numbers are masked."""
    session_id: str
    user_id: str
    goal: str
    tool: str
    args: dict[str, Any]
    agent_reason: str
    created_at: float


class ApprovalView(BaseModel):
    approval_id: str
    expires_at: float
    action: ActionView


class ApprovalDecision(Strict):
    decision: Literal["approve", "reject"]
    option: Literal["original", "safer"] = "original"


class AuditView(BaseModel):
    chain_valid: bool
    entries: list[dict[str, Any]]
