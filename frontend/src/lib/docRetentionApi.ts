import { MOCK } from "./config";
import { call } from "./api";

/** Retention of documents by type. Contract: backend/internal/api/document_retention.go. */
const enc = encodeURIComponent;

export interface DocType { id: string; name: string; description: string; start_event: string; keywords: string[]; archived: boolean }
export interface DocPolicy { office_id: string; type_id: string; retain_days: number; max_days: number; note: string }
export interface RunResult { at: string; dry_run: boolean; trashed: number; held: number; conflicts: number; capped: boolean; on_hold: boolean }
export interface DocOverview {
  types: DocType[]; policies: DocPolicy[]; folder_rules: { folder_id: string; type_id: string }[]; can_manage: boolean; start_events: string[];
  settings: { enabled: boolean; last_run_at?: string; last_result?: RunResult };
}
export interface PlanEntry { file_id: string; name: string; folder_path: string; type_name: string; source: string; state: string; due_at: string; age_days: number; rule: { retain_days: number; max_days: number; delete_after_days: number; conflict: boolean } }
export interface Plan { counts: Record<string, number>; samples: PlanEntry[]; unclassified: number; truncated: boolean }
export interface LogRow { id: string; file_name: string; folder_path: string; type_name: string; at: string; by: string; age_days: number; rule: { retain_days: number; max_days: number } }

const empty: DocOverview = { types: [], policies: [], folder_rules: [], can_manage: false, start_events: [], settings: { enabled: false } };

export const docRetentionApi = {
  overview: async (): Promise<DocOverview> => (MOCK ? empty : call("GET", "/document-retention")),
  createType: (b: { name: string; description?: string; start_event: string; keywords: string[] }): Promise<DocType> => call("POST", "/document-retention/types", b),
  setPolicy: (b: { office_id: string; type_id: string; retain_days: number; max_days: number; note?: string }): Promise<DocPolicy> => call("PUT", "/document-retention/policies", b),
  removePolicy: async (office: string, type: string): Promise<void> => { await call("DELETE", `/document-retention/policies?office_id=${enc(office)}&type_id=${enc(type)}`); },
  preview: (): Promise<Plan> => call("GET", "/document-retention/preview"),
  run: (): Promise<RunResult> => call("POST", "/document-retention/run", {}),
  janitor: (enabled: boolean): Promise<unknown> => call("PUT", "/document-retention/janitor", { enabled }),
  log: async (): Promise<LogRow[]> => { if (MOCK) return []; return (await call<{ log: LogRow[] }>("GET", "/document-retention/log?limit=50")).log ?? []; },
};
