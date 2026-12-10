/** AutoML: modes and caps, leaderboard insights, search log, blueprint, compare, quick challenger. */
import { api } from '@/api/client';

export interface AutomlLimits {
  modes: Array<'quick' | 'autopilot' | 'comprehensive' | 'manual'>;
  max_models: { min: number; max: number; cap: number | null };
  max_minutes: { min: number; max: number; cap: number | null };
  early_stopping: { patience_min: number; patience_max: number };
  search: {
    /** Share (0..1) of the rows Autopilot screens candidates on. */
    autopilot_sample: number;
    autopilot_top: number;
    comprehensive_top: number;
    min_sample_rows: number;
  };
  quick_folds: number;
}

export type RecommendationKind = 'most_accurate' | 'fast_accurate' | 'deployment';

export interface Recommendation {
  kind: RecommendationKind;
  trial_id: string;
  /** `best_score`, `same_accuracy_faster`, `best_and_fastest`, `stable_fast_close_to_best`, `no_clean_candidate`. */
  reason: string;
  params: { score?: number | null; gap_pct?: number | null; speedup?: number | null; holdout?: number | null };
}

export interface InsightRow {
  trial_id: string;
  name: string;
  model_id: string;
  kind: string | null;
  position: number;
  stage: number;
  sample: number | null;
  full_data: boolean;
  cv: number | null;
  holdout: number | null;
  train_ms: number | null;
  latency_ms_1k: number | null;
  latency_ms_row: number | null;
  size_bytes: number | null;
  overfit: boolean;
  warnings: boolean;
  promoted: boolean;
  frontier_latency: boolean;
  frontier_train: boolean;
  metrics: Record<string, number>;
}

export interface Insights {
  run_id: string;
  task: string | null;
  metric: string | null;
  higher_is_better: boolean;
  metrics: string[];
  rows: InsightRow[];
  baseline: { trial_id: string; cv: number | null } | null;
  recommendations: Recommendation[];
  mode: string | null;
}

export interface LogEntry {
  trial_id: string | null;
  name: string;
  model_id: string;
  stage: number;
  status: string;
  is_baseline: boolean;
  sample: number | null;
  rows: number | null;
  score: number | null;
  duration_ms: number | null;
  /** `advanced`, `eliminated`, `retrained`, `skipped_budget`, `skipped_models`, `skipped_early_stop` or null. */
  decision: string | null;
  parent: string | null;
  rank: number | null;
}

export interface SearchLog {
  run_id: string;
  status: string;
  settings: {
    mode: string;
    stages: number;
    max_models: number | null;
    max_minutes: number | null;
    early_stopping: { patience: number; min_delta: number } | null;
    sample: number | null;
    capped_by_account?: { max_models?: number; max_minutes?: number };
  } | null;
  metric: string | null;
  entries: LogEntry[];
  counts: Record<string, number>;
  budget_used_minutes: number | null;
}

export interface CompareRow {
  trial_id: string;
  name: string;
  model_id: string;
  status: string;
  metrics: Record<string, number | null>;
  diff_to_first: Record<string, number | null>;
  train_ms: number | null;
  latency_ms_1k: number | null;
  size_bytes: number | null;
  overfit: boolean;
}

export interface CompareResult {
  metrics: string[];
  higher_is_better: Record<string, boolean>;
  trials: CompareRow[];
}

export type BlueprintKind =
  | 'input'
  | 'impute'
  | 'encode'
  | 'scale'
  | 'features'
  | 'select'
  | 'resample'
  | 'transform'
  | 'model'
  | 'output';

export interface BlueprintNode {
  id: string;
  kind: BlueprintKind;
  label: string;
  cls: string;
  module: string;
  params: Record<string, unknown>;
  columns: string[] | null;
}

export interface Blueprint {
  nodes: BlueprintNode[];
  edges: Array<{ source: string; target: string }>;
  truncated: boolean;
  model: { cls: string; module: string; params: Record<string, unknown>; wrapper: string | null } | null;
}

export interface ChallengerBody {
  deployment_id: string;
  mode: 'shadow' | 'split';
  split_percent?: number;
  name?: string;
  label?: string;
}

const run = (runId: string) => `/runs/${encodeURIComponent(runId)}`;

export const automlApi = {
  limits: (scope?: { workspaceId?: string | null; experimentId?: string | null }) =>
    api
      .get<AutomlLimits>('/automl/limits', {
        params: {
          ...(scope?.workspaceId ? { workspace_id: scope.workspaceId } : {}),
          ...(scope?.experimentId ? { experiment_id: scope.experimentId } : {}),
        },
      })
      .then((r) => r.data),
  insights: (runId: string, metric?: string | null) =>
    api
      .get<Insights>(`${run(runId)}/automl/insights`, { params: metric ? { metric } : {} })
      .then((r) => r.data),
  log: (runId: string) => api.get<SearchLog>(`${run(runId)}/automl/log`).then((r) => r.data),
  compare: (runId: string, trialIds: string[]) =>
    api
      .get<CompareResult>(`${run(runId)}/automl/compare`, { params: { trial_ids: trialIds.join(',') } })
      .then((r) => r.data),
  blueprint: (runId: string, trialId: string) =>
    api
      .get<Blueprint>(`${run(runId)}/trials/${encodeURIComponent(trialId)}/blueprint`)
      .then((r) => r.data),
  challenger: (runId: string, trialId: string, body: ChallengerBody) =>
    api
      .post<{ challenger: { id: string; mode: string }; pipeline_id: string; promoted: boolean }>(
        `${run(runId)}/trials/${encodeURIComponent(trialId)}/challenger`,
        body,
      )
      .then((r) => r.data),
};

/** AutoDoc: technical documentation of a model, and the workspace's template for it. */
export type AutodocFormat = 'html' | 'pdf' | 'docx';
export type AutodocSection = 'overview' | 'data' | 'features' | 'blueprint' | 'validation' | 'limitations';

export interface AutodocTemplate {
  title: string;
  header_text: string;
  footer_text: string;
  sections: AutodocSection[];
  has_logo: boolean;
  available_sections: AutodocSection[];
}

export interface AutodocTemplateInput {
  title: string;
  header_text: string;
  footer_text: string;
  sections: AutodocSection[];
  /** Omit to keep the logo; `''` removes it. */
  logo_png_b64?: string;
}

export const autodocApi = {
  template: (workspaceId: string) =>
    api.get<AutodocTemplate>(`/workspaces/${encodeURIComponent(workspaceId)}/autodoc-template`).then((r) => r.data),
  saveTemplate: (workspaceId: string, body: AutodocTemplateInput) =>
    api
      .put<AutodocTemplate>(`/workspaces/${encodeURIComponent(workspaceId)}/autodoc-template`, body)
      .then((r) => r.data),
  path: (runId: string, trialId: string, format: AutodocFormat, lang: 'en' | 'es') =>
    `/runs/${encodeURIComponent(runId)}/trials/${encodeURIComponent(trialId)}/autodoc?format=${format}&lang=${lang}&download=true`,
};
