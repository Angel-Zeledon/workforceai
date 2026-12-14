/** Data validation suites, dataset versions and lineage impact (see services/api `api/dataval.py`). */

import { api } from './client';

export type RuleStatus = 'pass' | 'warn' | 'fail';
export type RunStatus = RuleStatus | 'error';
export type StagePolicy = 'off' | 'warn' | 'block';
export const STAGES = ['ingest', 'refresh', 'train', 'batch_score', 'schedule'] as const;
export type Stage = (typeof STAGES)[number];

export interface RuleResult {
  rule_id: string | null;
  type: string;
  severity: 'warn' | 'fail';
  status: RuleStatus;
  code: string;
  message: string;
  params?: Record<string, unknown>;
  examples?: unknown[];
}

export interface SuiteRun {
  id: string;
  suite_id: string;
  data_source_id: string;
  dataset_id: string | null;
  stage: string;
  status: RunStatus;
  passed: number;
  warned: number;
  failed: number;
  rows_checked: number | null;
  sampled: boolean;
  blocked: boolean;
  quarantined?: number;
  error: string | null;
  duration_ms: number | null;
  created_at: string | null;
  results?: RuleResult[];
}

export interface Suite {
  id: string;
  workspace_id: string;
  data_source_id: string;
  name: string;
  description: string | null;
  rules: Record<string, unknown>[];
  policy: Record<Stage, StagePolicy>;
  reference_dataset_id: string | null;
  enabled: boolean;
  /** Rows that break a row-level rule are set aside instead of silently dropped. */
  quarantine_enabled?: boolean;
  quarantined_open?: number;
  schedule: {
    frequency: 'off' | 'hourly' | 'daily' | 'weekly';
    next_run_at: string | null;
    last_status: string | null;
  };
  last_run: SuiteRun | null;
}

export interface DatasetVersion {
  id: string;
  version: number;
  parent_id: string | null;
  status: string;
  content_hash: string | null;
  row_count: number | null;
  column_count: number;
  source_kind: string | null;
  trigger: string | null;
  file_kept: boolean;
  created_at: string | null;
}

export interface VersionDiff {
  identical: boolean;
  rows: { from: number | null; to: number | null; delta: number | null };
  schema_changes: { kind: string; column: string; to_column?: string }[];
  breaking: boolean;
  stats: {
    available: boolean;
    changes?: { column: string; [k: string]: unknown }[];
  };
  row_diff: {
    available: boolean;
    reason?: string;
    added?: number;
    removed?: number;
    changed?: number;
    unchanged?: number;
    added_sample?: Record<string, unknown>[];
    removed_sample?: Record<string, unknown>[];
  };
}

export interface ImpactNode {
  kind: string;
  id: string;
  label: string;
  hops: number;
}

export interface Impact {
  summary: {
    runs: number;
    model_versions: number;
    models: number;
    deployments: number;
    live_deployments: number;
    predictions: number;
  };
  affected: Record<string, ImpactNode[]>;
}

export type QuarantineStatus = 'open' | 'released' | 'discarded';

export interface QuarantinedRow {
  id: string;
  suite_id: string;
  run_id: string | null;
  origin: 'suite' | 'stream';
  row_position: number | null;
  row: Record<string, unknown>;
  reasons: { rule_id: string | null; type: string; code: string }[];
  status: QuarantineStatus;
  created_at: string | null;
}

export interface QuarantineList {
  items: QuarantinedRow[];
  total: number;
  counts: Record<QuarantineStatus, number>;
  cap: number | null;
  open_in_workspace: number;
}

export interface ImportPreview {
  format: 'great_expectations' | 'pandera';
  name: string | null;
  rules: Record<string, unknown>[];
  skipped: { source: string; code: string; detail: string }[];
  total: number;
  imported: number;
  suite: Suite | null;
}

/** Rule types that judge single rows (they can set rows aside). */
export const EXTRA_RULE_TYPES = ['expression', 'aggregate'] as const;

export const datavalApi = {
  importSuite: (
    dsId: string,
    body: { content: string; format?: 'auto' | 'great_expectations' | 'pandera'; create?: boolean; name?: string; quarantine_enabled?: boolean },
  ) => api.post<ImportPreview>(`/data-sources/${dsId}/validation/import`, body).then((r) => r.data),
  quarantine: (suiteId: string, status: QuarantineStatus | 'all' = 'open') =>
    api
      .get<QuarantineList>(`/validation/suites/${suiteId}/quarantine`, { params: { status, limit: 50 } })
      .then((r) => r.data),
  resolveQuarantine: (suiteId: string, status: 'released' | 'discarded', ids?: string[]) =>
    api
      .post<{ resolved: number; status: string }>(`/validation/suites/${suiteId}/quarantine/resolve`, { status, ...(ids ? { ids } : {}) })
      .then((r) => r.data),
  cleanCopy: (suiteId: string, name?: string) =>
    api
      .post<{ data_source_id: string; name: string; rows: number; removed: number }>(
        `/validation/suites/${suiteId}/clean-copy`,
        name ? { name } : {},
      )
      .then((r) => r.data),

  suites: (dsId: string) =>
    api.get<{ suites: Suite[] }>(`/data-sources/${dsId}/validation/suites`).then((r) => r.data.suites),
  suggest: (dsId: string) =>
    api
      .post<{ rules: Record<string, unknown>[]; policy: Record<string, string> }>(
        `/data-sources/${dsId}/validation/suggest`,
      )
      .then((r) => r.data),
  create: (dsId: string, body: { name: string; rules: Record<string, unknown>[] }) =>
    api.post<Suite>(`/data-sources/${dsId}/validation/suites`, body).then((r) => r.data),
  update: (suiteId: string, body: Partial<Pick<Suite, 'rules' | 'policy' | 'enabled' | 'name' | 'quarantine_enabled'>>) =>
    api.put<Suite>(`/validation/suites/${suiteId}`, body).then((r) => r.data),
  remove: (suiteId: string) => api.delete<void>(`/validation/suites/${suiteId}`).then((r) => r.data),
  run: (suiteId: string) => api.post<SuiteRun>(`/validation/suites/${suiteId}/run`).then((r) => r.data),
  runs: (suiteId: string) =>
    api.get<{ runs: SuiteRun[] }>(`/validation/suites/${suiteId}/runs`).then((r) => r.data.runs),
  getRun: (runId: string) => api.get<SuiteRun>(`/validation/runs/${runId}`).then((r) => r.data),
  schedule: (suiteId: string, frequency: string) =>
    api.put<Suite>(`/validation/suites/${suiteId}/schedule`, { frequency }).then((r) => r.data),
  versions: (dsId: string) =>
    api
      .get<{ versions: DatasetVersion[]; active_id: string | null }>(`/data-sources/${dsId}/versions`)
      .then((r) => r.data),
  diff: (dsId: string, from: string, to: string, key: string) =>
    api
      .get<VersionDiff>(`/data-sources/${dsId}/versions/diff`, {
        params: { from, to, ...(key.trim() ? { key: key.trim() } : {}) },
      })
      .then((r) => r.data),
  impact: (wsId: string, kind: string, id: string) =>
    api
      .get<Impact>(`/workspaces/${wsId}/lineage/impact`, { params: { node_kind: kind, node_id: id } })
      .then((r) => r.data),
};
