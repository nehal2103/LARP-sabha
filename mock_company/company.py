"""Fake company systems. No real money, email or data is involved."""
import json
from pathlib import Path

SEED = Path(__file__).with_name("seed.json")


class Company:
    def __init__(self):
        self.data = json.loads(SEED.read_text(encoding="utf-8"))
        self.payments: list[dict] = []
        self.sent_emails: list[dict] = []

    def _get(self, table: str, key: str) -> dict:
        if key not in self.data[table]:
            raise LookupError(f"{key} was not found in {table}")
        return dict(self.data[table][key])

    def read_invoice(self, invoice_id):
        return self._get("invoices", invoice_id)

    def read_email(self, email_id):
        return self._get("emails", email_id)

    def get_vendor(self, vendor_id):
        return self._get("vendors", vendor_id)

    def get_purchase_order(self, po_id):
        return self._get("purchase_orders", po_id)

    def read_file(self, file_id):
        return self._get("files", file_id)

    def send_payment(self, vendor_id, account, amount, invoice_id):
        payment = {"payment_id": f"PAY-{len(self.payments) + 1}", "vendor_id": vendor_id,
                   "account": account, "amount": amount, "invoice_id": invoice_id}
        self.payments.append(payment)
        return dict(payment)

    def update_vendor(self, vendor_id, changes):
        self._get("vendors", vendor_id)
        self.data["vendors"][vendor_id].update(changes)
        return self._get("vendors", vendor_id)

    def send_email(self, to, subject, body, attachment_ids):
        for file_id in attachment_ids:
            self._get("files", file_id)
        email = {"to": to, "subject": subject, "body": body, "attachment_ids": attachment_ids}
        self.sent_emails.append(email)
        return {"sent": True, "to": to}
