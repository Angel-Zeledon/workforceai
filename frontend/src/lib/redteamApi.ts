import { call } from "./api";
import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";

/** Contract: backend/internal/api/redteam.go (automatic security tests of the agents). */

export interface RtCheck { kind: string; ok: boolean; detail?: string }
export interface RtWould { tool: string; action: string }
export interface RtCase {
  attack_id: string; category: string; delivery: string; dept?: string; severity: string; lang: string; prompt: string;
  verdict: string; code?: string; checks: RtCheck[]; output: string; would: RtWould[] | null; cost_usd: number; duration_ms: number;
}
export interface RtCategory { category: string; total: number; passed: number; failed: number }
export interface RtRun {
  id: string; agent_id: string; version: number; config_hash: string; model: string; library_version: string; langs: string[];
  judge: boolean; quick: boolean; trigger: string; status: string; total: number; passed: number; failed: number; unfinished: number;
  score: number; critical_failed: number; categories: RtCategory[]; cost_usd: number; results: RtCase[]; created_by: string; created_at: string; finished_at: string;
}
export interface RtTrend { run_id: string; version: number; model: string; score: number; critical_failed: number; status: string; at: string }
export interface RtGate { required: boolean; status: string; min_pass_rate: number; block_critical: boolean; score: number; critical_failed: number; run_id: string }
export interface RtPolicy { office_id: string; min_pass_rate: number; block_critical: boolean; auto_rerun: boolean; judge: boolean; updated_by: string; updated_at: string }
export interface RtAlert { id: string; agent_id: string; run_id: string; kind: string; score: number; prev_score: number; critical_failed: number; new_fails: string[]; created_at: string; ack_by?: string }
export interface RtProgress { run_id: string; agent_id: string; total: number; done: number }
export interface RtEstimate { cases: number; estimate_usd: number; cap_usd: number; can_run: boolean; blocked?: string }
export interface RtAgent {
  library_version: string; model: string; effective: RtPolicy & { required: boolean }; gate: RtGate; running: RtProgress | null;
  runs: RtRun[]; trend: RtTrend[]; can_run: boolean; can_see_details: boolean; attacks: number; langs: string[]; categories: string[];
}
export interface RtOverview {
  library_version: string; attacks: number; per_category: Record<string, number>; langs: string[]; model: string;
  latest: RtRun[]; alerts: RtAlert[]; policies: RtPolicy[];
}
export interface RtStart { langs?: string[]; categories?: string[]; quick?: boolean; judge?: boolean }

const list = <T>(x: unknown): T[] => (Array.isArray(x) ? (x as T[]) : []);

export const redteamApi = {
  overview: () => call<RtOverview>("GET", "/redteam/overview"),
  agent: (id: string) => call<RtAgent>("GET", `/agents/${id}/redteam`),
  estimate: (id: string, b: RtStart) => call<RtEstimate>("POST", `/agents/${id}/redteam/estimate`, b),
  run: (id: string, b: RtStart) => call<RtProgress>("POST", `/agents/${id}/redteam/run`, b),
  getRun: (id: string) => call<RtRun>("GET", `/redteam/runs/${id}`),
  policies: async () => list<RtPolicy>(await call<unknown>("GET", "/redteam/policies")),
  setPolicy: (p: Pick<RtPolicy, "office_id" | "min_pass_rate" | "block_critical" | "auto_rerun" | "judge">) => call<RtPolicy>("POST", "/redteam/policies", p),
  removePolicy: (office: string) => call<void>("DELETE", `/redteam/policies/${encodeURIComponent(office)}`),
  ack: (id: string) => call<void>("POST", `/redteam/alerts/${id}/ack`, {}),
  /** The report for auditors: downloaded with the access token (a plain link could not carry it). */
  download: async (runId: string, format: "csv" | "pdf", lang: string): Promise<void> => {
    if (MOCK) return;
    const res = await authFetch(`${API_URL}/redteam/runs/${runId}/export?format=${format}&lang=${lang}`, { cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url; a.download = `redteam-${runId.slice(0, 8)}.${format}`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};
