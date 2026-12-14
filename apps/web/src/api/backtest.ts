/**
 * Check a model on new data: start a background check of a trained model or a
 * deployment, follow it, read the result and start a confirmed retrain.
 * Nothing here trains or replaces a model by itself.
 */
import { api } from '@/api/client';

export type BacktestTarget =
  | { kind: 'trial'; runId: string; trialId: string }
  | { kind: 'deployment'; deploymentId: string };

export type BacktestStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type VerdictStatus = 'better' | 'as_good' | 'worse' | 'unclear';

export interface BacktestMetric {
  name: string;
  original: number | null;
  new: number | null;
  delta: number | null;
  higher_is_better: boolean;
  primary: boolean;
}

export interface BacktestVerdict {
  status: VerdictStatus;
  metric: string | null;
  original: number | null;
  new: number | null;
  threshold: number | null;
  margin_pct: number;
  noise: number | null;
  rows: number;
  needed: number | null;
  reason: string | null;
}

export interface BacktestBusiness {
  available: boolean;
  reason?: string;
  source?: 'deployment_rule' | 'saved_decision';
  positive_class?: string;
  threshold?: number;
  rows?: number;
  acted?: number;
  acted_share?: number | null;
  right?: number;
  wrong?: number;
  right_share?: number | null;
  real_positives?: number;
  caught?: number;
  missed?: number;
  caught_share?: number | null;
  original?: {
    acted_share: number | null;
    right_share: number | null;
    caught_share: number | null;
  } | null;
  money?: {
    currency: string | null;
    net: number | null;
    nothing: number | null;
    expected: number | null;
  } | null;
}

export interface BacktestDrift {
  status: string;
  score?: number | null;
  rows?: number;
  needed?: number | null;
  reference?: number;
  reason?: string;
  features?: Array<{ name: string; score: number; psi: number | null; kind: string }>;
}

export interface BacktestWarning {
  code: string;
  params: Record<string, unknown>;
}

export interface BacktestResult {
  task: string;
  target: string;
  subject: { kind: string; name: string | null };
  metrics: BacktestMetric[];
  primary_metric: string | null;
  verdict: BacktestVerdict;
  baseline: { metric: string; value: number | null } | null;
  business: BacktestBusiness | null;
  drift: BacktestDrift | null;
  positive_class: string | null;
  data: {
    rows_total: number;
    rows_scored: number;
    rows_without_outcome: number;
    ignored_columns: string[];
    needed: number;
    small: boolean;
    last_known?: string;
  };
  warnings: BacktestWarning[];
  series?: Array<{ period: string; actual: number; forecast: number }>;
}

export interface Backtest {
  id: string;
  kind: 'trial' | 'deployment';
  run_id: string | null;
  trial_id: string | null;
  deployment_id: string | null;
  data_source_id: string | null;
  target: string | null;
  positive_class: string | null;
  status: BacktestStatus;
  progress: { phase: string };
  error: { code: string; message: string; params: Record<string, unknown> } | null;
  retrain: { run_id: string; started_at: string } | null;
  created_at: string | null;
  finished_at: string | null;
  result?: BacktestResult | null;
  summary?: {
    verdict: VerdictStatus;
    metric: string | null;
    original: number | null;
    new: number | null;
    rows: number | null;
  };
}

export interface BacktestStart {
  data_source_id: string;
  target?: string;
  positive_class?: string;
}

export type RetrainMode = 'combined' | 'new_only';

export interface RetrainPreview {
  status: 'preview' | 'started';
  pipeline_spec_id: string;
  pipeline_name: string;
  data_source_id: string;
  mode: RetrainMode;
  /** Rows the new run would train on. */
  rows: number | null;
  rows_new: number;
  rows_original: number | null;
  duplicates_removed: number;
  rows_combined: number | null;
  target: string;
  promotes_automatically: boolean;
  run_id?: string;
}

export interface BacktestPreflight {
  ok: boolean;
  rows: number;
  rows_labelled: number;
  needed: number;
  small: boolean;
  target: string;
  missing_columns: string[];
  extra_columns: string[];
  errors: Array<{ code: string; params: Record<string, unknown> }>;
  warnings: BacktestWarning[];
}

export interface BacktestLimits {
  max_rows: number;
  min_rows: Record<string, number>;
  min_per_class: number;
  margin_pct: number;
  tasks: string[];
}

function base(t: BacktestTarget): string {
  return t.kind === 'trial'
    ? `/runs/${t.runId}/trials/${t.trialId}/backtests`
    : `/deployments/${t.deploymentId}/backtests`;
}

export const backtestApi = {
  limits: () => api.get<BacktestLimits>('/backtests/limits').then((r) => r.data),
  start: (t: BacktestTarget, body: BacktestStart) =>
    api.post<Backtest>(base(t), body).then((r) => r.data),
  list: (t: BacktestTarget) => api.get<Backtest[]>(base(t)).then((r) => r.data),
  get: (id: string) => api.get<Backtest>(`/backtests/${id}`).then((r) => r.data),
  preflight: (t: BacktestTarget, body: BacktestStart) =>
    api.post<BacktestPreflight>(`${base(t)}/preflight`, body).then((r) => r.data),
  retrain: (id: string, confirm: boolean, mode: RetrainMode = 'combined') =>
    api.post<RetrainPreview>(`/backtests/${id}/retrain`, { confirm, mode }).then((r) => r.data),
};
