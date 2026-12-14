import { call } from "./api";

/** Contracts: backend/internal/api/agent_identity.go, session_trace.go, observability.go. */

export interface IdentityCard {
  subject: string;
  kind: string;
  agent_id: string;
  name: string;
  office_id: string;
  office_name: string;
  owner_id: string;
  owner_name: string;
  purpose: string;
  version: number;
  permissions: string[];
  state: string;
  reason?: string;
  fingerprint: string;
  epoch: number;
  key_id: string;
  issuer: string;
  jwks_path: string;
  revoked_at?: string;
  last_issued?: string;
  issued_24h: number;
}
export interface IdentityCredential { issued_at: string; expires_at: string; audience?: string; on_behalf_of?: string; used?: boolean }
export interface IdentityView { card: IdentityCard; can_revoke: boolean; recent: IdentityCredential[] }

export interface TraceStep {
  at: string;
  kind: string;
  agent?: string;
  agent_version?: number;
  text?: string;
  model?: string;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  latency_ms?: number;
  status?: string;
  tool?: string;
  action?: string;
  risk?: string;
  decision?: string;
  from_agent?: string;
  decided_by?: string[];
  waited_ms?: number;
}
export interface TraceTotals { model_calls: number; tool_calls: number; approvals: number; handoffs: number; cost_usd: number; latency_ms: number; errors: number }
export interface SessionTrace {
  request_id: string;
  title: string;
  status: string;
  office_name: string;
  asked_by: { id: string; name: string };
  created_at: string;
  finished_at?: string;
  steps: TraceStep[];
  totals: TraceTotals;
  deliverable?: { agent: string; summary: string; confidence: number; report_title?: string };
  redacted: boolean;
  partial?: boolean;
}
export interface SessionRow { request_id: string; title: string; status: string; office_id?: string; office_name?: string; asked_by?: string; created_at: string; access: string }

export interface SloTarget { scope: string; scope_id: string; success_pct: number; p95_ms: number; window_days: number }
export interface SloRow {
  scope: string;
  id: string;
  name: string;
  parent?: string;
  target?: SloTarget;
  inherited?: boolean;
  status: string;
  budget_consumed: number;
  burn_24h: number;
  latency_over: boolean;
  tasks: number;
  failed: number;
  success_rate: number;
  p50_ms: number;
  p95_ms: number;
  cost_usd: number;
  cost_per_task_usd: number;
  errors: Record<string, number>;
  approvals: number;
  approval_wait_p50_ms: number;
  approval_wait_p95_ms: number;
}
export interface SloAlert { id: string; scope: string; scope_id: string; name?: string; kind: string; state: string; burn: number; opened_at: string }
export interface SloPanelData {
  report: { window_days: number; org: SloRow; departments: SloRow[]; agents: SloRow[]; alerts: SloAlert[] };
  targets: SloTarget[];
  can_edit: boolean;
}

export const observabilityApi = {
  identity: (agentId: string) => call<IdentityView>("GET", `/agents/${encodeURIComponent(agentId)}/identity`),
  revoke: (agentId: string, reason: string) => call<IdentityView>("POST", `/agents/${encodeURIComponent(agentId)}/identity/revoke`, { reason }),
  rotateKeys: () => call<{ kid: string }>("POST", "/agent-identity/keys/rotate", {}),
  traces: (scope: "mine" | "branch" | "all") => call<{ sessions: SessionRow[] }>("GET", `/session-traces?scope=${scope}`),
  trace: (id: string) => call<{ trace: SessionTrace; access: string }>("GET", `/requests/${encodeURIComponent(id)}/trace`),
  slo: () => call<SloPanelData>("GET", "/observability/slo"),
  setTarget: (t: SloTarget) => call<SloTarget>("PUT", "/observability/slo/targets", t),
  removeTarget: (scope: string, id: string) => call<unknown>("DELETE", `/observability/slo/targets?scope=${encodeURIComponent(scope)}&id=${encodeURIComponent(id)}`),
};
