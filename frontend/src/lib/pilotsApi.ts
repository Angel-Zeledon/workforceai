import { MOCK } from "./config";
import { call } from "./api";

/** Pilots. Contract: backend/internal/api/pilots.go. */
const enc = encodeURIComponent;

export interface PilotCriterion { id: string; name: string; metric: string; direction: string; target: number; manual_value?: number | null; manual_note?: string }
export interface EndPlan { handling: string; keep_days: number; export: boolean; delete_at: string; held: boolean; already_pending: boolean; available: boolean; deletes: boolean; blockers: string[] }
export interface DataResult extends EndPlan { scheduled: boolean; error?: string }
export interface PilotDecision { outcome: string; note: string; by: string; at: string; new_decision_date?: string; data?: DataResult }

export interface Pilot {
  id: string; name: string; sponsor_id: string; sponsor_name: string; status: string; phase: string; days_left: number;
  start_date: string; decision_date: string; budget_usd: number; offices: string[]; participants: { user_id: string; name: string }[];
  criteria: PilotCriterion[]; data_handling: string; keep_days: number; note: string; extensions: number; decisions: PilotDecision[];
}
export interface PilotProgress extends PilotCriterion { value: number | null; baseline: number | null; status: string; few: boolean }
export interface PilotDashboard {
  phase: string; days_left: number; days_total: number; days_gone: number; criteria: PilotProgress[]; met: number; spend_usd: number;
  spend_pct: number | null; active_people: number; named_total: number; cases: number; recommendation: string;
}
export interface PilotDetail { pilot: Pilot; dashboard: PilotDashboard; can_decide: boolean; can_convert: boolean; can_edit: boolean }
export interface PilotInput {
  name: string; sponsor_id: string; start_date: string; decision_date: string; budget_usd: number; offices: string[]; participants: string[];
  criteria: { name: string; metric: string; direction: string; target: number }[]; data_handling: string;
}

export const pilotsApi = {
  list: async (): Promise<{ pilots: Pilot[]; can_create: boolean; gate_enforced: boolean }> => (MOCK ? { pilots: [], can_create: false, gate_enforced: false } : call("GET", "/pilots")),
  endPreview: (id: string): Promise<EndPlan> => call("GET", `/pilots/${enc(id)}/end-preview`),
  get: (id: string): Promise<PilotDetail> => call("GET", `/pilots/${enc(id)}`),
  create: (b: PilotInput): Promise<Pilot> => call("POST", "/pilots", b),
  update: (id: string, b: Partial<{ participants: string[]; offices: string[]; budget_usd: number; note: string; data_handling: string }>): Promise<Pilot> => call("PUT", `/pilots/${enc(id)}`, b),
  manual: (id: string, cid: string, value: number, note: string): Promise<Pilot> => call("PUT", `/pilots/${enc(id)}/criteria/${enc(cid)}/value`, { value, note }),
  decide: (id: string, outcome: string, note: string, newDate = "", confirmName = ""): Promise<Pilot> => call("POST", `/pilots/${enc(id)}/decision`, { outcome, note, ...(newDate ? { new_decision_date: newDate } : {}), ...(confirmName ? { confirm_org_name: confirmName } : {}) }),
};
