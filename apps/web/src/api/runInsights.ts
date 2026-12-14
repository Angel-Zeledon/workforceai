/** Run diff (`GET /runs/{a}/diff/{b}`) and the time estimate of a run about to start (`POST /runs/estimate`). */

import { api } from './client';

export interface DiffEntryChange {
  key: string;
  old: unknown;
  new: unknown;
}
export interface DiffEntryValue {
  key: string;
  value: unknown;
}
export interface MappingDiff {
  added: DiffEntryValue[];
  removed: DiffEntryValue[];
  changed: DiffEntryChange[];
  count: number;
}
export interface FeatureDiff {
  added: string[];
  removed: string[];
  type_settings: MappingDiff;
  column_list_available: boolean;
  count: number;
}
export interface ValueShift {
  old: number | null;
  new: number | null;
}
export interface DatasetDiff {
  source_changed: boolean;
  version_changed: boolean;
  rows: { old: number; new: number; delta: number; relative: number | null } | null;
  null_rate: { old: number; new: number; delta: number } | null;
  columns: Array<{ column: string; mean: ValueShift; std: ValueShift }>;
  stats_available: boolean;
  changed: boolean;
}
export type MetricDirection = 'improved' | 'worsened' | 'unchanged';
export type MetricDiff =
  | { metric: null; available: false }
  | {
      metric: string;
      available: true;
      old: number;
      new: number;
      delta: number;
      relative: number | null;
      direction: MetricDirection;
      lower_is_better: boolean;
    };
export type DiffArea = 'dataset' | 'features' | 'hyperparameters' | 'config' | 'seed';
export interface ImpactItem {
  area: DiffArea;
  summary: string;
  rank: number;
  metric_direction?: MetricDirection;
}
export interface RunDiff {
  run_id: string;
  other_run_id: string;
  hyperparameters: MappingDiff;
  config: MappingDiff;
  features: FeatureDiff;
  dataset: DatasetDiff;
  seed: { old: unknown; new: unknown; changed: boolean };
  metric: MetricDiff;
  impact: ImpactItem[];
  impact_is_heuristic: boolean;
  impact_note: string;
  identical: boolean;
}

export interface RunEstimateRequest {
  workspace_id: string;
  task: string;
  n_rows: number;
  n_cols: number;
  /** Kinds: fit, compare, tune, ensemble, blend, stack. */
  models?: string[];
  n_models?: number;
  n_steps?: number;
}
export interface RunEstimate {
  low: number;
  expected: number;
  high: number;
  /** `history` when measured on this workspace's finished runs, else a heuristic. */
  basis: string;
  n_samples: number;
}

export const runInsightsApi = {
  diff: (runId: string, otherRunId: string) =>
    api.get<RunDiff>(`/runs/${encodeURIComponent(runId)}/diff/${encodeURIComponent(otherRunId)}`).then((r) => r.data),
  estimate: (body: RunEstimateRequest) => api.post<RunEstimate>('/runs/estimate', body).then((r) => r.data),
};
