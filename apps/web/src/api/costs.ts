/** Reproducibility records and cost management (prices, usage, budgets, idle resources). */

import { api } from '@/api/client';

// ── reproducibility ──────────────────────────────────────────────────

export interface ReproWarning {
  code: string;
  severity: 'info' | 'warning';
  params: Record<string, unknown>;
}

export interface ReproEnvironmentInfo {
  env_hash: string;
  python_version: string;
  platform_name: string | null;
  engine_versions: Record<string, string>;
  package_count: number;
}

export interface ReproRecord {
  id: string;
  scope: 'run' | 'trial';
  run_id: string;
  trial_id: string | null;
  origin: 'server' | 'agent' | 'client';
  data_hash: string | null;
  data_hash_source: string | null;
  data_version: number | null;
  dataset_id: string | null;
  data_source_id: string | null;
  data_ref: Record<string, unknown>;
  pipeline_spec_id: string | null;
  pipeline_spec_version: number | null;
  spec_hash: string | null;
  git_commit: string | null;
  git_dirty: boolean | null;
  git_repo: string | null;
  environment: ReproEnvironmentInfo | null;
  image_digest: string | null;
  seeds: Record<string, unknown>;
  hardware: { cpu_count?: number | null; memory_gb?: number | null; gpu_count?: number; gpus?: string[] };
  warnings: ReproWarning[];
  captured_at: string;
}

export interface RunRepro {
  run_id: string;
  recorded: boolean;
  run: ReproRecord | null;
  trials: ReproRecord[];
  environments_used: number;
  warnings: ReproWarning[];
}

export interface TrialComparison {
  model_id: string;
  kind: string;
  name: string;
  match: boolean;
  max_rel_diff?: number;
  reason?: string;
  metrics: { metric: string; original: number; repeated: number; rel_diff: number; ok: boolean }[];
}

export interface ReproductionReport {
  verdict: 'reproduced' | 'diverged' | 'failed';
  tolerance?: { rtol: number; atol: number };
  trials?: {
    match: boolean;
    trials_compared: number;
    trials_matching: number;
    pairs: TrialComparison[];
    only_in_original: { name: string }[];
    only_in_repeat: { name: string }[];
  };
  environment?: { same: boolean; added: string[]; removed: string[]; changed: unknown[] };
  explanations?: string[];
  error?: string;
}

export interface Reproduction {
  id: string;
  source_run_id: string;
  new_run_id: string | null;
  status: 'running' | 'reproduced' | 'diverged' | 'failed' | 'cancelled';
  rtol: number;
  atol: number;
  report: ReproductionReport | null;
  created_at: string;
}

export type EnvFormat = 'requirements' | 'conda' | 'json';

export const reproApi = {
  get: (runId: string) => api.get<RunRepro>(`/runs/${runId}/repro`).then((r) => r.data),
  reproduce: (runId: string, body: { rtol?: number; atol?: number; allow_data_change?: boolean }) =>
    api.post<Reproduction>(`/runs/${runId}/reproduce`, body).then((r) => r.data),
  list: (runId: string) => api.get<Reproduction[]>(`/runs/${runId}/reproductions`).then((r) => r.data),
  environmentUrl: (runId: string, format: EnvFormat) => `/runs/${runId}/environment?format=${format}`,
};

// ── costs ────────────────────────────────────────────────────────────

export interface CostPrice {
  id: string;
  target: string;
  cpu_hour: number;
  gpu_hour: number;
  mem_gb_hour: number;
  default_cpu_cores: number;
  default_mem_gb: number;
  currency: string;
}

export interface CostPrices {
  targets: string[];
  prices: CostPrice[];
  currency: string;
}

export interface CostItem {
  key: string;
  name: string | null;
  cost: number;
  llm_cost: number;
  total: number;
  cpu_hours: number;
  gpu_hours: number;
  mem_gb_hours: number;
  seconds: number;
  input_tokens: number;
  output_tokens: number;
  llm_calls: number;
}

export interface CostSummary {
  group_by: string;
  currency: string;
  total: number;
  compute_total: number;
  llm_total: number;
  cpu_hours: number;
  gpu_hours: number;
  mem_gb_hours: number;
  items: CostItem[];
}

export type BudgetState = 'ok' | 'warn' | 'exceeded' | 'disabled';

export interface CostBudget {
  id: string;
  name: string;
  scope_kind: 'workspace' | 'project' | 'experiment' | 'user';
  scope_id: string | null;
  amount: number;
  currency: string;
  warn_pct: number;
  block_new_jobs: boolean;
  include_llm: boolean;
  enabled: boolean;
  spent: number;
  percent: number;
  state: BudgetState;
  blocking: boolean;
}

export interface BudgetCreate {
  name: string;
  scope_kind: CostBudget['scope_kind'];
  scope_id?: string | null;
  amount: number;
  currency?: string;
  warn_pct?: number;
  block_new_jobs?: boolean;
  include_llm?: boolean;
}

export interface CostAlert {
  id: string;
  budget: string | null;
  level: 'warn' | 'exceeded';
  period: string;
  spent: number;
  amount: number;
  created_at: string;
}

export interface IdleReport {
  deployments: {
    id: string;
    endpoint_slug: string;
    idle_days: number;
    monthly_cost: number;
    currency: string;
    cost_while_idle: number;
  }[];
  notebooks: {
    id: string;
    name: string | null;
    idle_hours: number;
    monthly_cost: number;
    currency: string;
    cost_while_idle: number;
  }[];
  potential_monthly_saving: number;
}

export interface RunCost {
  run_id: string;
  cost: number;
  currency: string;
  cpu_hours: number;
  gpu_hours: number;
  priced: boolean;
}

export interface DeploymentCost {
  total: number;
  this_month: number;
  last_30_days: number;
  hours: number;
  currency: string;
  priced: boolean;
}

export interface PeriodQuery {
  start?: string;
  end?: string;
}

export const costsApi = {
  prices: (ws: string) => api.get<CostPrices>(`/workspaces/${ws}/costs/prices`).then((r) => r.data),
  putPrice: (ws: string, target: string, body: Omit<CostPrice, 'id' | 'target'>) =>
    api.put<CostPrice>(`/workspaces/${ws}/costs/prices/${encodeURIComponent(target)}`, body).then((r) => r.data),
  deletePrice: (ws: string, target: string) =>
    api.delete(`/workspaces/${ws}/costs/prices/${encodeURIComponent(target)}`).then(() => undefined),
  summary: (ws: string, params: PeriodQuery & { group_by: string }) =>
    api.get<CostSummary>(`/workspaces/${ws}/costs/summary`, { params }).then((r) => r.data),
  csvUrl: (ws: string, params: PeriodQuery) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => !!v) as [string, string][]);
    return `/workspaces/${ws}/costs/export.csv${q.toString() ? `?${q}` : ''}`;
  },
  idle: (ws: string) => api.get<IdleReport>(`/workspaces/${ws}/costs/idle`).then((r) => r.data),
  budgets: (ws: string) => api.get<CostBudget[]>(`/workspaces/${ws}/costs/budgets`).then((r) => r.data),
  createBudget: (ws: string, body: BudgetCreate) =>
    api.post<CostBudget>(`/workspaces/${ws}/costs/budgets`, body).then((r) => r.data),
  deleteBudget: (id: string) => api.delete(`/costs/budgets/${id}`).then(() => undefined),
  alerts: (ws: string) => api.get<CostAlert[]>(`/workspaces/${ws}/costs/alerts`).then((r) => r.data),
  runCost: (runId: string) => api.get<RunCost>(`/runs/${runId}/cost`).then((r) => r.data),
  deploymentCost: (id: string) => api.get<DeploymentCost>(`/deployments/${id}/cost`).then((r) => r.data),
};

/** Download a CSV (or any file) the API serves behind the auth header. */
export async function downloadFile(url: string, filename: string): Promise<void> {
  const res = await api.get<Blob>(url, { responseType: 'blob' });
  const href = URL.createObjectURL(res.data);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(href);
}

/** ISO start of a period: this month, or the last N days. */
export function periodStart(period: 'month' | 'days30' | 'days90', now: Date = new Date()): string {
  if (period === 'month') return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1)).toISOString();
  const days = period === 'days30' ? 30 : 90;
  return new Date(now.getTime() - days * 86_400_000).toISOString();
}

/** Money for display: grouping and the currency code, 2 decimals (more when tiny). */
export function formatMoney(value: number, currency: string): string {
  const digits = value !== 0 && Math.abs(value) < 0.01 ? 4 : 2;
  return `${new Intl.NumberFormat(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value)} ${currency}`;
}
