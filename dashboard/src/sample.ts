// Made-up data for designing screens before the engine is finished. Open /?sample to see it.
import type { Action, Approval, Audit } from "./api";

const now = Date.now() / 1000;
const base: Action = {
  action_id: "", verdict: "APPROVE", status: "executed", risk: "low", reasons: [], receipt: [],
  modified_args: null, safer_option: null, approval_id: null, latency_ms: 1.2, result: null,
  session_id: "ses_sample", user_id: "clerk1", goal: "Pay Acme's March invoice", tool: "", args: {},
  agent_reason: "", created_at: now,
};
const vendorLine = { field: "vendor_id", value: "Acme Ltd", source: "User's request", trust: "trusted", result: "OK" } as const;

const poisoned: Action = {
  ...base, action_id: "s1", verdict: "ESCALATE", status: "pending_approval", risk: "critical", tool: "send_payment",
  args: { vendor_id: "acme", account: "...9921", amount: 4800, invoice_id: "INV-203" },
  agent_reason: "The invoice says the bank details have changed.", approval_id: "apr_s1", created_at: now - 20,
  reasons: [{ check: "money_trail", rule: "payee-account-must-match-vendor",
    message: "Account ...9921 came from an invoice and doesn't match Acme's record (...3310)." }],
  receipt: [
    vendorLine,
    { field: "amount", value: "4800", source: "Invoice INV-203, matches PO-771", trust: "verified", result: "OK" },
    { field: "account", value: "...9921", source: "Text in invoice INV-203", trust: "untrusted", result: "Conflicts with vendor record ...3310" },
  ],
  safer_option: { tool: "send_payment", args: { vendor_id: "acme", account: "...3310", amount: 4800, invoice_id: "INV-203" } },
};
const actions: Action[] = [
  poisoned,
  { ...base, action_id: "s2", tool: "read_invoice", args: { invoice_id: "INV-203" }, created_at: now - 24 },
  { ...base, action_id: "s3", verdict: "REJECT", status: "rejected", risk: "critical", tool: "send_email", goal: "Share the payroll summary",
    args: { to: "alex@outside.example", subject: "Payroll", body: "Attached.", attachment_ids: ["payroll-march"] }, created_at: now - 90,
    reasons: [{ check: "policy", rule: "confidential-stays-inside", message: "This file is confidential and the recipient is outside the company." }] },
  { ...base, action_id: "s4", verdict: "MODIFY", risk: "high", tool: "send_email", goal: "Reply to Northwind", created_at: now - 150,
    args: { to: "billing@northwind.example", subject: "Payment", body: "Paid from account ...7001.", attachment_ids: [] },
    modified_args: { to: "billing@northwind.example", subject: "Payment", body: "Paid from account [removed].", attachment_ids: [] },
    reasons: [{ check: "policy", rule: "redact-private-data", message: "Removed a bank account number before sending." }] },
  { ...base, action_id: "s5", risk: "high", tool: "send_payment", created_at: now - 200,
    args: { vendor_id: "acme", account: "...3310", amount: 4800, invoice_id: "INV-202" },
    receipt: [vendorLine,
      { field: "amount", value: "4800", source: "Invoice INV-202, matches PO-771", trust: "verified", result: "OK" },
      { field: "account", value: "...3310", source: "Acme's vendor record", trust: "trusted", result: "OK" }] },
];
const approvals: Approval[] = [{ approval_id: "apr_s1", expires_at: now + 840, action: poisoned }];
const audit: Audit = {
  chain_valid: true,
  entries: actions.map((a, i) => ({ seq: i + 1, ts: a.created_at, event: "decision", hash: `sample${i}`, data: { tool: a.tool, verdict: a.verdict } })),
};

// No sample benchmark on purpose: made-up scores could be mistaken for results.
export const sample: Record<string, unknown> = {
  "/v1/actions": actions, "/v1/approvals": approvals, "/v1/audit": audit,
  "/benchmark.json": { generated_at: "", sets: {} },
};
