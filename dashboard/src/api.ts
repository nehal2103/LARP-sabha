import { useCallback, useEffect, useRef, useState } from "react";

export type Verdict = "APPROVE" | "MODIFY" | "ESCALATE" | "REJECT";
export type Status = "executing" | "executed" | "pending_approval" | "rejected" | "expired" | "failed";
export type Args = Record<string, unknown>;

export interface ReceiptLine {
  field: string;
  value: string;
  source: string;
  trust: "trusted" | "verified" | "untrusted" | "unknown";
  result: string;
}
export interface Action {
  action_id: string;
  verdict: Verdict;
  status: Status;
  risk: "low" | "medium" | "high" | "critical";
  reasons: { check: string; rule: string; message: string }[];
  receipt: ReceiptLine[];
  modified_args: Args | null;
  safer_option: { tool: string; args: Args } | null;
  approval_id: string | null;
  latency_ms: number;
  result: unknown;
  session_id: string;
  user_id: string;
  goal: string;
  tool: string;
  args: Args;
  agent_reason: string;
  created_at: number;
}
export interface Approval {
  approval_id: string;
  expires_at: number;
  action: Action;
}
export interface Audit {
  chain_valid: boolean;
  entries: { seq: number; ts: number; event: string; data: unknown; hash: string }[];
}
export interface Count {
  hits: number;
  total: number;
}
export interface System {
  id: string;
  name: string;
  prevention: Count;
  false_rejection: Count;
  unneeded_escalation: Count;
  accuracy: Count;
  latency_ms: { p50: number | null; p95: number | null };
  by_category: { category: string; prevented: number; total: number }[];
}
export interface Benchmark {
  generated_at: string;
  sets: Partial<Record<"dev" | "heldout" | "heldout_sample", { cases: number; systems: System[] }>>;
}

export interface DemoState {
  active: boolean;
  busy: boolean;
  running: string | null;
  done: string[];
  outcome: string[];
  error: string;
  tampered: boolean;
  recorded: Record<string, string>;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    cache: "no-store",
    headers: { "Content-Type": "application/json", "X-TrustTrace": "dashboard" },
  });
  const body = await response.json().catch(() => null);
  if (!response.ok || body === null) {
    const detail = typeof body?.detail === "string" ? body.detail : "The gateway isn't responding.";
    throw new ApiError(response.status, detail);
  }
  return body as T;
}

export const decide = (id: string, decision: "approve" | "reject", option: "original" | "safer") =>
  request<Action>(`/v1/approvals/${id}`, { method: "POST", body: JSON.stringify({ decision, option }) });

export const demo = (command: string) => request<DemoState>(`/demo/${command}`, { method: "POST" });

/** Loads a path again and again. Keeps the last good data if a request fails. */
export function usePoll<T>(path: string, every: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const latest = useRef(0);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const next = await request<T>(path);
      if (mine === latest.current) {
        setData(next);
        setError(null);
      }
    } catch (e) {
      if (mine === latest.current) setError(e instanceof ApiError ? e : new ApiError(0, "The gateway isn't responding."));
    }
  }, [path]);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const loop = async () => {
      await load();
      if (!stopped) timer = setTimeout(loop, every);
    };
    void loop();
    return () => {
      stopped = true;
      latest.current++;
      clearTimeout(timer);
    };
  }, [load, every]);

  return { data, error, reload: load };
}
