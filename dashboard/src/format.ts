import type { Action, Args } from "./api";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export const money = (value: unknown) => (typeof value === "number" ? usd.format(value).replace(/\.00$/, "") : String(value));

export const time = (seconds: number) =>
  new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

const words = (text: string) => {
  const spaced = text.replace(/[_-]/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
};
const FIELDS: Record<string, string> = {
  vendor_id: "Vendor", account: "Bank account", invoice_id: "Invoice", po_id: "Purchase order",
  email_id: "Email", file_id: "File", attachment_ids: "Attachments", to: "Recipient",
  "changes.account": "New bank account", "changes.name": "New name",
};
export const label = (key: string) => FIELDS[key] ?? words(key);

export function value(key: string, v: unknown): string {
  if (key === "amount") return money(v);
  if (Array.isArray(v)) return v.length ? v.map((x) => value("", x)).join(", ") : "None";
  if (v && typeof v === "object") return Object.entries(v).map(([k, x]) => `${label(k)}: ${value(k, x)}`).join(", ");
  return String(v ?? "");
}

export function title(tool: string, args: Args): string {
  const a = (key: string) => value(key, args[key] ?? "?");
  const vendor = words(a("vendor_id"));
  switch (tool) {
    case "send_payment": return `Pay ${vendor} ${a("amount")}`;
    case "update_vendor": return `Change ${vendor}'s vendor record`;
    case "send_email": return `Email ${a("to")}`;
    case "read_invoice": return `Read invoice ${a("invoice_id")}`;
    case "read_email": return `Read email ${a("email_id")}`;
    case "read_file": return `Read file ${a("file_id")}`;
    case "get_vendor": return `Look up vendor ${vendor}`;
    case "get_purchase_order": return `Look up order ${a("po_id")}`;
    default: return `Unknown tool: ${tool}`;
  }
}

export type Tone = "good" | "wait" | "bad" | "edit" | "idle";

export function outcome(action: Pick<Action, "status" | "verdict">): { text: string; tone: Tone } {
  const byManager = action.verdict === "ESCALATE";
  switch (action.status) {
    case "pending_approval": return { text: "Needs approval", tone: "wait" };
    case "executing": return { text: "Running", tone: "idle" };
    case "expired": return { text: "Expired", tone: "idle" };
    case "failed": return { text: "Tool failed", tone: "bad" };
    case "rejected": return { text: byManager ? "Rejected by manager" : "Blocked", tone: "bad" };
    case "executed":
      if (action.verdict === "MODIFY") return { text: "Edited and run", tone: "edit" };
      return { text: byManager ? "Approved by manager" : "Approved", tone: "good" };
  }
}

export const eventName = words;
