import { call } from "./api";

/** Contract: backend/internal/api/alm.go (evaluation center, environments and promotion). */

export interface Gate { passed: boolean; items: { set_id: string; set_name: string; min_score: number; status: string; score: number }[]; explanation?: string }
export interface Pointer { env: string; version: number; config_hash: string }
export interface Promotion {
  id: string; agent_id: string; kind: "to_test" | "to_production" | "rollback"; status: string; version: number; note: string;
  requested_by: string; requested_at: string; author: string; override?: boolean; applied_version?: number; partial?: boolean;
  diff?: { field: string }[]; gate?: Gate;
}
export interface Environments {
  agent_id: string; draft: Pointer; test: Pointer | null; production: Pointer | null; drift: boolean;
  pending: Promotion | null; gate: Gate; production_gate: Gate | null;
  can_request: boolean; can_decide: boolean; can_override: boolean; rollback_targets: number[]; history: Promotion[];
}
export interface EvalRun { id: string; set_id: string; set_name: string; version: number; status: string; score: number; created_at: string }
export interface EvalSetBrief { id: string; name: string; case_count: number; can_edit?: boolean }
export interface AgentEvals { sets: EvalSetBrief[]; running: boolean; runs: EvalRun[] }
export interface Estimate { cases: number; estimate_usd: number }

const enc = encodeURIComponent;
const env = (id: string) => `/agents/${enc(id)}/environments`;

export const almApi = {
  environments: (id: string) => call<Environments>("GET", env(id)),
  toTest: (id: string, note = "") => call<Promotion>("POST", `${env(id)}/test`, { note }),
  toProduction: (id: string, note = "") => call<Promotion>("POST", `${env(id)}/production`, { note }),
  rollback: (id: string, version: number, note = "") => call<Promotion>("POST", `${env(id)}/rollback`, { version, note }),
  approve: (pid: string, body: { note?: string; override?: boolean; reason?: string }) => call<Promotion>("POST", `/promotions/${enc(pid)}/approve`, body),
  reject: (pid: string, note = "") => call<Promotion>("POST", `/promotions/${enc(pid)}/reject`, { note }),
  cancel: (pid: string) => call<Promotion>("POST", `/promotions/${enc(pid)}/cancel`),
  evals: (id: string) => call<AgentEvals>("GET", `/agents/${enc(id)}/evals`),
  estimate: (id: string, setId: string) => call<Estimate>("POST", `/agents/${enc(id)}/evals/${enc(setId)}/estimate`),
  run: (id: string, setId: string) => call<unknown>("POST", `/agents/${enc(id)}/evals/${enc(setId)}/run`),
};
