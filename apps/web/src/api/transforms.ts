/** SQL models, DAG, runs, backfills, stored data contracts and incremental sync (services/api `api/transforms.py`, `api/data_contracts.py`). */
import { api } from '@/api/client';

export type Materialize = 'view' | 'table' | 'incremental';
export type EngineChoice = 'auto' | 'duckdb' | 'source';
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'partial' | 'cancelled';
export type ModelRunStatus = 'pending' | 'running' | 'succeeded' | 'unchanged' | 'failed' | 'skipped' | 'cancelled';

export interface ModelFreshness {
  status: 'fresh' | 'stale' | 'never' | 'n/a';
  age_hours: number | null;
  sla_hours: number | null;
}

export interface ModelDeps {
  models?: string[];
  data?: string[];
  tables?: string[];
  vars?: string[];
}

export interface TransformModel {
  id: string;
  name: string;
  description: string | null;
  materialize: Materialize;
  engine: EngineChoice;
  unique_key: string[];
  incremental_column: string | null;
  connection_id: string | null;
  write_to: { connection_id: string; table: string; mode?: 'append' | 'merge' | null; keys?: string[] } | null;
  tags: string[];
  freshness_sla_hours: number | null;
  enabled: boolean;
  latest_version: number;
  data_source_id: string | null;
  deps: ModelDeps;
  tests_count: number;
  last_run_at: string | null;
  last_status: string | null;
  last_rows: number | null;
  last_dataset_version: number | null;
  last_success_at: string | null;
  freshness: ModelFreshness;
  sql?: string;
  tests?: Record<string, unknown>[];
  column_docs?: Record<string, string>;
}

export interface ModelInput {
  name?: string;
  description?: string | null;
  sql?: string;
  materialize?: Materialize;
  unique_key?: string[];
  incremental_column?: string | null;
  engine?: EngineChoice;
  connection_id?: string | null;
  write_to?: TransformModel['write_to'];
  tests?: Record<string, unknown>[];
  tags?: string[];
  column_docs?: Record<string, string>;
  freshness_sla_hours?: number | null;
  enabled?: boolean;
  note?: string;
}

export interface ModelVersion {
  id: string;
  version: number;
  sql: string;
  sql_hash: string;
  note: string | null;
  created_at: string | null;
  config: Record<string, unknown>;
}

export interface DagNode {
  id: string;
  kind: 'model' | 'data' | 'table';
  name: string;
  layer: number;
  materialize?: Materialize;
  last_status?: string | null;
  freshness?: ModelFreshness;
  tests_count?: number;
}

export interface Dag {
  nodes: DagNode[];
  edges: { from: string; to: string }[];
  order: string[];
  layers: string[][];
  missing: string[];
  problem: string | null;
}

export interface TestResult {
  rule_id?: string | null;
  type: string;
  severity: 'warn' | 'fail';
  status: 'pass' | 'warn' | 'fail';
  code: string;
  message: string;
  count?: number;
}

export interface ModelRun {
  id: string;
  model_name: string;
  model_version: number | null;
  status: ModelRunStatus;
  materialize: Materialize | null;
  engine: string | null;
  rows_in: number | null;
  rows_out: number | null;
  rows_added: number | null;
  dataset_id: string | null;
  dataset_version: number | null;
  duration_ms: number | null;
  tests_status: string | null;
  tests?: TestResult[];
  compiled_sql?: string | null;
  error_code: string | null;
  error: string | null;
  error_params: Record<string, unknown> | null;
  attempts: number;
}

export interface TransformRun {
  id: string;
  status: RunStatus;
  trigger: string;
  selection: Record<string, unknown>;
  vars: Record<string, unknown> | null;
  backfill_id: string | null;
  partition_key: string | null;
  pipeline_run_id: string | null;
  plan: string[];
  summary: { models: number; succeeded: number; unchanged: number; failed: number; skipped: number; rows_added: number } | null;
  error_code: string | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
  models?: ModelRun[];
}

export interface RunInput {
  models?: string[];
  tags?: string[];
  upstream?: boolean;
  downstream?: boolean;
  full_refresh?: boolean;
  tests?: boolean;
  variables?: Record<string, string | number>;
}

export type Granularity = 'hour' | 'day' | 'week' | 'month';

export interface BackfillInput {
  start: string;
  end: string;
  granularity: Granularity;
  selection?: RunInput;
  pipeline_id?: string;
  concurrency?: number;
  max_retries?: number;
}

export interface BackfillPartition {
  key: string;
  start: string;
  end: string;
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  attempts: number;
  run_id: string | null;
  error_code?: string | null;
}

export interface Backfill {
  id: string;
  target_kind: 'transforms' | 'pipeline';
  pipeline_id: string | null;
  start: string;
  end: string;
  granularity: Granularity;
  concurrency: number;
  max_retries: number;
  status: RunStatus;
  partitions: BackfillPartition[];
  counts: Record<string, number>;
  total: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface PreviewResult {
  engine: string;
  compiled_sql: string;
  columns: { name: string; dtype: string }[];
  rows: Record<string, unknown>[];
}

export interface ModelDoc {
  id: string;
  name: string;
  description: string | null;
  materialize: Materialize;
  tags: string[];
  latest_version: number;
  freshness: ModelFreshness;
  last_status: string | null;
  last_rows: number | null;
  sql: string;
  columns: { name: string; dtype: string | null; description: string | null }[];
  tests: Record<string, unknown>[];
  reads: ModelDeps;
  read_by: string[];
  documented: boolean;
}

export interface TransformUsage {
  models: number;
  models_max: number | null;
  runs_today: number;
  runs_per_day_max: number | null;
  backfill_partitions_max: number;
}

// ------------------------------------------------------------------ contracts

export interface ContractColumn {
  name: string;
  dtype: 'int' | 'float' | 'str' | 'bool' | 'datetime';
  nullable?: boolean;
  min?: number;
  max?: number;
  allowed_values?: unknown[];
  regex?: string;
}

export interface ContractSpec {
  columns?: ContractColumn[];
  min_rows?: number;
  max_rows?: number;
  max_row_change_pct?: number;
  max_age_hours?: number;
  date_column?: string;
  freshness_sla_hours?: number;
}

export interface ContractViolation {
  code: string;
  column: string | null;
  severity: 'error' | 'warn';
  count: number;
  message: string;
  message_es?: string;
}

export type Freshness = {
  status: 'fresh' | 'stale' | 'unknown' | 'no_sla';
  age_hours: number | null;
  sla_hours: number | null;
  as_of: string | null;
};

export interface StoredContract {
  id: string;
  data_source_id: string;
  data_source_name: string | null;
  spec: ContractSpec;
  enabled: boolean;
  check_on_refresh: boolean;
  alerts: { webhook: boolean; email: boolean };
  last_status: 'ok' | 'breached' | 'error' | null;
  last_checked_at: string | null;
  last_violations: ContractViolation[];
  last_rows: number | null;
  breach_since: string | null;
  breach_checks: number;
  age_hours: number | null;
  freshness: Freshness | null;
  schedule: { frequency: 'off' | 'hourly' | 'daily' | 'weekly'; next_run_at: string | null; last_status: string | null };
}

export interface ContractCheck {
  id: string;
  status: 'ok' | 'breached' | 'error';
  trigger: string;
  rows: number | null;
  age_hours: number | null;
  dataset_version: number | null;
  violations: ContractViolation[];
  alerted: boolean;
  created_at: string | null;
}

export interface FreshnessRow extends Freshness {
  data_source_id: string;
  name: string;
  contract_status: string | null;
  has_contract: boolean;
}

export type SyncMode = 'full' | 'incremental' | 'append';

export interface SyncState {
  supported: boolean;
  sync: { mode: SyncMode; cursor_column?: string; keys?: string[] };
  state: { cursor: string | number | null; delta_rows?: number; full?: boolean } | null;
}

const w = (ws: string) => `/workspaces/${ws}`;

export const transformsApi = {
  models: (ws: string) => api.get<{ total: number; items: TransformModel[] }>(`${w(ws)}/transforms/models`).then((r) => r.data.items),
  model: (id: string) => api.get<TransformModel>(`/transforms/models/${id}`).then((r) => r.data),
  createModel: (ws: string, body: ModelInput) => api.post<TransformModel>(`${w(ws)}/transforms/models`, body).then((r) => r.data),
  updateModel: (id: string, body: ModelInput) => api.put<TransformModel>(`/transforms/models/${id}`, body).then((r) => r.data),
  deleteModel: (id: string) => api.delete(`/transforms/models/${id}`).then(() => undefined),
  versions: (id: string) => api.get<{ items: ModelVersion[] }>(`/transforms/models/${id}/versions`).then((r) => r.data.items),
  testModel: (id: string) =>
    api.post<{ status: string; results: TestResult[]; rows: number }>(`/transforms/models/${id}/test`).then((r) => r.data),
  preview: (ws: string, sql: string, variables?: Record<string, string | number>) =>
    api.post<PreviewResult>(`${w(ws)}/transforms/preview`, { sql, variables }).then((r) => r.data),
  dag: (ws: string) => api.get<Dag>(`${w(ws)}/transforms/dag`).then((r) => r.data),
  docs: (ws: string) => api.get<{ items: ModelDoc[] }>(`${w(ws)}/transforms/docs`).then((r) => r.data.items),
  usage: (ws: string) => api.get<TransformUsage>(`${w(ws)}/transforms/usage`).then((r) => r.data),
  runs: (ws: string) => api.get<{ total: number; items: TransformRun[] }>(`${w(ws)}/transforms/runs`).then((r) => r.data.items),
  run: (id: string) => api.get<TransformRun>(`/transforms/runs/${id}`).then((r) => r.data),
  startRun: (ws: string, body: RunInput) => api.post<TransformRun>(`${w(ws)}/transforms/runs`, body).then((r) => r.data),
  cancelRun: (id: string) => api.post<TransformRun>(`/transforms/runs/${id}/cancel`).then((r) => r.data),
  startBackfill: (ws: string, body: BackfillInput) => api.post<Backfill>(`${w(ws)}/transforms/backfills`, body).then((r) => r.data),
  backfills: (ws: string) => api.get<{ items: Backfill[] }>(`${w(ws)}/transforms/backfills`).then((r) => r.data.items),
  backfill: (id: string) => api.get<Backfill>(`/transforms/backfills/${id}`).then((r) => r.data),
  cancelBackfill: (id: string) => api.post<Backfill>(`/transforms/backfills/${id}/cancel`).then((r) => r.data),
};

export const contractsApi = {
  get: (ds: string) =>
    api.get<{ contract: StoredContract | null; freshness: Freshness }>(`/data-sources/${ds}/contract`).then((r) => r.data),
  put: (ds: string, body: { spec: ContractSpec; enabled?: boolean; check_on_refresh?: boolean; alerts?: { webhook: boolean; email: boolean } }) =>
    api.put<StoredContract>(`/data-sources/${ds}/contract`, body).then((r) => r.data),
  remove: (ds: string) => api.delete(`/data-sources/${ds}/contract`).then(() => undefined),
  check: (ds: string) => api.post<ContractCheck & { contract: StoredContract }>(`/data-sources/${ds}/contract/check`).then((r) => r.data),
  checks: (ds: string) => api.get<{ items: ContractCheck[] }>(`/data-sources/${ds}/contract/checks`).then((r) => r.data.items),
  schedule: (ds: string, body: { frequency: 'off' | 'hourly' | 'daily' | 'weekly'; hour?: number }) =>
    api.put<StoredContract>(`/data-sources/${ds}/contract/schedule`, body).then((r) => r.data),
  suggest: (ds: string) => api.post<{ advisory: boolean; spec: ContractSpec; rows: number }>(`/data-sources/${ds}/contract/suggest`).then((r) => r.data),
  list: (ws: string) => api.get<{ items: StoredContract[] }>(`${w(ws)}/data-contracts`).then((r) => r.data.items),
  freshness: (ws: string) => api.get<{ items: FreshnessRow[] }>(`${w(ws)}/data-freshness`).then((r) => r.data.items),
};

export const syncApi = {
  get: (ds: string) => api.get<SyncState>(`/data-sources/${ds}/sync`).then((r) => r.data),
  put: (ds: string, body: { mode: SyncMode; cursor_column?: string | null; keys?: string[] }) =>
    api.put<SyncState>(`/data-sources/${ds}/sync`, body).then((r) => r.data),
  reset: (ds: string) => api.post<SyncState>(`/data-sources/${ds}/sync/reset`).then((r) => r.data),
  /** Refresh now, ignoring the cursor. */
  refreshFull: (ds: string) => api.post(`/data-sources/${ds}/refresh`, null, { params: { full: true } }).then((r) => r.data),
};
