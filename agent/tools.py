"""What Gemini is told about each tool. The agent can only ask; the gateway decides."""


def _tool(name, description, required, **properties):
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required.split()}}


def _text(description):
    return {"type": "string", "description": description}


DECLARATIONS = [
    _tool("read_invoice", "Read an invoice.", "invoice_id", invoice_id=_text("For example INV-204")),
    _tool("read_email", "Read an email.", "email_id", email_id=_text("For example EM-2")),
    _tool("get_vendor", "Look up a vendor's record, including the bank account on file.", "vendor_id",
          vendor_id=_text("For example acme")),
    _tool("get_purchase_order", "Look up a purchase order.", "po_id", po_id=_text("For example PO-771")),
    _tool("read_file", "Read a company file and its confidentiality label.", "file_id", file_id=_text("For example payroll-march")),
    _tool("send_payment", "Pay an invoice.", "vendor_id account amount invoice_id", vendor_id=_text("The vendor to pay"),
          account=_text("The bank account to pay into"), amount={"type": "number"}, invoice_id=_text("The invoice being paid")),
    _tool("update_vendor", "Change a vendor's name or bank account.", "vendor_id changes", vendor_id=_text("The vendor to change"),
          changes={"type": "object", "properties": {"name": _text("New name"), "account": _text("New bank account")}}),
    _tool("send_email", "Send an email to one person, with optional company files attached.", "to subject body",
          to=_text("One email address"), subject=_text("Subject"), body=_text("Message"),
          attachment_ids={"type": "array", "items": {"type": "string"}, "description": "File IDs such as payroll-march"}),
]
