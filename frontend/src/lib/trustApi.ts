import { call } from "./api";
import type { Agent } from "./types";

/** Contract: backend/internal/api/trust.go and docs/architecture/trust-ladder.md (additive, /api/v1). */

export type Level = Agent["autonomy"];
export type Recommendation = "none" | "promote" | "demote" | "demote_auto" | "probation" | "at_ceiling" | "cooldown" | "gathering";
export type CriterionKey = "decisions" | "approval_rate" | "high_risk_rejections" | "policy_denials" | "task_failure_rate" | "quality" | "employee_test" | "real_cases" | "shadow";
export type TriggerKey = "high_risk_rejection" | "rejection_burst" | "policy_incident" | "low_approval_rate" | "high_task_failure_rate" | "low_quality" | "failed_employee_test" | "rejected_after_promotion" | "regression_failed";
export type ProposalStatus = "pending" | "accepted" | "declined" | "applied" | "reverted" | "superseded";

export interface TrustCounts {
  approved: number; rejected: number; high_risk_rejected: number; recent_rejected: number; policy_denials: number;
  tasks_done: number; tasks_failed: number; tasks_blocked: number;
  /** approvals decided in seconds: shown as information, never counted */
  hasty?: number;
}
/** "good of of": 19 of 20 cases right. needed is the minimum sample the rule asks for. */
export interface Sample { good: number; of: number; needed: number }
export interface Criterion {
  key: CriterionKey; value: number | null; threshold: number; op: string; status: "met" | "unmet" | "not_available";
  /** information only: it never decides a promotion (the approval rate) */
  info?: boolean; sample?: Sample;
}
export interface TrustSettings { min_cases: number; shadow_tasks: number; hasty_seconds: number }
export interface ShadowEvidence { target: number; done: number; agreed: number; hasty: number; open: number }
export interface Trigger { key: TriggerKey; value: number | null; threshold: number; op: string; auto: boolean; fired: boolean }
export interface Probation { active: boolean; until: string; decisions: number; min_decisions: number; days: number }
export interface Proposal {
  id: string; agent_id: string; kind: "promotion" | "demotion"; from_level: Level; to_level: Level; status: ProposalStatus; auto: boolean;
  reasons: string[]; created_at: string; resolved_at?: string; resolved_by?: string; note?: string;
  evidence: { since: string; counts: TrustCounts; criteria: Criterion[]; triggers: Trigger[]; ceiling: Level; methodology_version: number };
}
export interface AgentTrust {
  agent_id: string; name: string; role: string; level: Level; ceiling: Level;
  tracking_since: string; level_since: string; evidence_since: string;
  counts: TrustCounts; quality: { score: number; trend: string } | null;
  employee_test?: { run_id: string; score: number; passed: number; total: number; at: string } | null;
  recommendation: Recommendation; target?: Level; next_level?: Level; at_ceiling: boolean;
  probation: Probation; criteria: Criterion[]; triggers: Trigger[];
  /** 0..1 toward the next level */
  progress: number;
  pending: Proposal | null; last_change: Proposal | null; can_revert: boolean;
  shadow?: ShadowEvidence | null; settings?: TrustSettings;
}
export interface TrustMethodology {
  version: number; window_days: number; probation_days: number; probation_decisions: number; min_task_sample: number;
  burst_hours: number; decline_cooldown_days: number; revert_days: number;
  promotion: { key: CriterionKey; op: string; threshold: number }[];
  demotion: { key: TriggerKey; op: string; threshold: number; auto?: boolean }[];
  promotion_needs_human: boolean; auto_demotion: boolean;
  min_cases?: number; shadow_tasks?: number; hasty_seconds?: number;
}
export interface TrustAgentResponse { methodology: TrustMethodology; generated_at: string; agent: AgentTrust }

export interface ShadowAction { tool: string; action: string; recipients?: string[]; preview?: Record<string, string>; risk?: string }
export interface ShadowCase {
  id: string; status: "open" | "answered" | "compared"; prompt: string; summary?: string; answer?: string; agreed?: boolean | null;
  proposal?: ShadowAction[]; hasty?: boolean; created_at: string;
}
export interface ShadowStatus {
  mode: { enabled: boolean; target: number; started_at: string } | null; evidence: ShadowEvidence; cases: ShadowCase[]; settings: TrustSettings;
}

const enc = encodeURIComponent;

export const trustApi = {
  agent: (id: string) => call<TrustAgentResponse>("GET", `/agents/${enc(id)}/trust`),
  overview: () => call<{ methodology: TrustMethodology; generated_at: string; agents: AgentTrust[] }>("GET", "/trust/agents"),
  proposals: (id: string, limit = 10) => call<Proposal[]>("GET", `/agents/${enc(id)}/trust/proposals?limit=${limit}`),
  evaluate: (id: string) => call<{ methodology: TrustMethodology; agent: AgentTrust }>("POST", `/agents/${enc(id)}/trust/evaluate`),
  accept: (pid: string, note = "") => call<Proposal>("POST", `/trust/proposals/${enc(pid)}/accept`, { note }),
  decline: (pid: string, note = "") => call<Proposal>("POST", `/trust/proposals/${enc(pid)}/decline`, { note }),
  settings: () => call<{ settings: TrustSettings; floors: Record<string, number> }>("GET", "/trust/settings"),
  saveSettings: (s: TrustSettings) => call<{ settings: TrustSettings }>("PUT", "/trust/settings", s),
  shadow: (id: string) => call<ShadowStatus>("GET", `/agents/${enc(id)}/shadow`),
  shadowStart: (id: string, target?: number) => call<ShadowStatus>("POST", `/agents/${enc(id)}/shadow/start`, target ? { target } : {}),
  shadowStop: (id: string) => call<ShadowStatus>("POST", `/agents/${enc(id)}/shadow/stop`, {}),
  /** The next task WITHOUT the agent's proposal. */
  shadowNext: (id: string) => call<{ case: ShadowCase | null; status: ShadowStatus }>("POST", `/agents/${enc(id)}/shadow/next`, {}),
  shadowAnswer: (id: string, caseId: string, answer: string) => call<ShadowCase>("POST", `/agents/${enc(id)}/shadow/cases/${enc(caseId)}/answer`, { answer }),
  shadowCompare: (id: string, caseId: string, agreed: boolean) => call<ShadowCase>("POST", `/agents/${enc(id)}/shadow/cases/${enc(caseId)}/compare`, { agreed }),
  revert: (pid: string, note = "") => call<Proposal>("POST", `/trust/proposals/${enc(pid)}/revert`, { note }),
};
