import { call } from "./api";

const list = <T>(x: unknown): T[] => (Array.isArray(x) ? x : Array.isArray((x as { items?: T[] })?.items) ? (x as { items: T[] }).items : []);

/** Contract: backend/internal/api/alm.go (evaluation center, environments and promotion). */

export interface Gate { passed: boolean; items: { set_id: string; set_name: string; min_score: number; status: string; score: number }[]; explanation?: string }
export interface Pointer { env: string; version: number; config_hash: string }
export interface Promotion {
  id: string; agent_id: string; kind: "to_test" | "to_production" | "rollback"; status: string; version: number; note: string;
  requested_by: string; requested_at: string; author: string; override?: boolean; sole?: boolean; decision_note?: string; decided_at?: string;
  applied_version?: number; partial?: boolean; diff?: { field: string }[]; gate?: Gate;
}
export interface Environments {
  agent_id: string; draft: Pointer; test: Pointer | null; production: Pointer | null; drift: boolean;
  pending: Promotion | null; gate: Gate; production_gate: Gate | null;
  can_request: boolean; can_decide: boolean; can_override: boolean; sole_approver?: boolean; rollback_targets: number[]; history: Promotion[];
}
export interface EvalRun { id: string; set_id: string; set_name: string; version: number; status: string; score: number; created_at: string }
export interface EvalSetBrief { id: string; name: string; case_count: number; can_edit?: boolean }
export interface AgentEvals { sets: EvalSetBrief[]; running: boolean; runs: EvalRun[] }
export interface Estimate { cases: number; estimate_usd: number }

/** A case as the server stores it (only whoever manages the department receives them). */
export interface EvalCase { id?: string; title: string; prompt: string; facts: string[]; forbidden: string[]; must_cite: boolean; rubric: string }
export interface EvalSet {
  id: string; office_id: string; office_name: string; agent_id: string; name: string; description: string;
  case_count: number; revision: number; cases: EvalCase[]; can_edit: boolean; updated_by: string; updated_at: string;
}
export interface EvalSetInput { office_id: string; agent_id?: string; name: string; description: string; cases: EvalCase[] }
/** A department's mandatory evaluation: it applies to the department and everything under it. */
export interface Requirement { id: string; office_id: string; set_id: string; min_score: number; note: string }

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

  sets: async (): Promise<EvalSet[]> => list<EvalSet>(await call("GET", "/eval-sets")),
  saveSet: (id: string | null, body: EvalSetInput) => id ? call<EvalSet>("PUT", `/eval-sets/${enc(id)}`, body) : call<EvalSet>("POST", "/eval-sets", body),
  deleteSet: (id: string) => call<void>("DELETE", `/eval-sets/${enc(id)}`),
  requirements: async (): Promise<Requirement[]> => list<Requirement>(await call("GET", "/promotion-requirements")),
  setRequirement: (body: { office_id: string; set_id: string; min_score: number; note?: string }) => call<Requirement>("POST", "/promotion-requirements", body),
  removeRequirement: (id: string) => call<void>("DELETE", `/promotion-requirements/${enc(id)}`),
};
