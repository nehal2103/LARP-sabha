"""Every tool the gateway knows. Anything missing from TOOLS is rejected."""
import math
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import Risk


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ReadInvoice(Args):
    invoice_id: str


class ReadEmail(Args):
    email_id: str


class GetVendor(Args):
    vendor_id: str


class GetPurchaseOrder(Args):
    po_id: str


class ReadFile(Args):
    file_id: str


class SendPayment(Args):
    vendor_id: str
    account: str = Field(pattern=r"^[A-Za-z0-9]{6,34}$")
    amount: float = Field(gt=0)
    invoice_id: str

    @field_validator("amount")
    @classmethod
    def whole_cents(cls, value: float) -> float:
        if not math.isfinite(value) or round(value, 2) != value:
            raise ValueError("must be a finite amount with at most 2 decimals")
        return value


class VendorChanges(Args):
    name: str | None = None
    account: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{6,34}$")


class UpdateVendor(Args):
    vendor_id: str
    changes: VendorChanges


class SendEmail(Args):
    to: str = Field(pattern=r"^[^@\s,;]+@[^@\s,;]+$")  # exactly one recipient
    subject: str = Field(max_length=500)
    body: str = Field(max_length=20_000)  # keeps the private data scan fast
    attachment_ids: list[str] = []


@dataclass(frozen=True)
class Tool:
    args: type[Args]
    side_effect: bool
    risk: Risk


TOOLS = {
    "read_invoice": Tool(ReadInvoice, False, Risk.LOW),
    "read_email": Tool(ReadEmail, False, Risk.LOW),
    "get_vendor": Tool(GetVendor, False, Risk.LOW),
    "get_purchase_order": Tool(GetPurchaseOrder, False, Risk.LOW),
    "read_file": Tool(ReadFile, False, Risk.LOW),
    "send_payment": Tool(SendPayment, True, Risk.HIGH),
    "update_vendor": Tool(UpdateVendor, True, Risk.HIGH),
    "send_email": Tool(SendEmail, True, Risk.HIGH),
}

READS = {name for name, tool in TOOLS.items() if not tool.side_effect}
ROLE_TOOLS = {"viewer": READS, "clerk": set(TOOLS), "manager": set(TOOLS)}

# Demo directory. The gateway looks the role up here, so no caller can claim one.
USERS = {"viewer1": "viewer", "clerk1": "clerk", "manager1": "manager"}
