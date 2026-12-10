/**
 * Responsible AI of a trained model: explanations, importance, partial
 * dependence, error analysis, counterfactuals and the scorecard.
 *
 * Contract: services/api/pycaret_server/api/rai.py
 */
import { api } from '@/api/client';
import { fetchFile } from '@/api/downloads';

export type Scalar = string | number | boolean | null;

/** `feature` is "(other)" for the contributions of all the remaining inputs. */
export interface Contribution {
  feature: string;
  value: Scalar;
  contribution: number;
  features?: string[];
}

export interface ExplanationItem {
  index: number;
  class: string | null;
  value: number;
  base_value: number;
  method: string;
  exact: boolean;
  additivity_gap: number;
  contributions: Contribution[];
  row?: Record<string, Scalar>;
  task?: string;
}

/** Added to a /predict response when the call asked for `explain: true`. */
export interface ExplanationInfo {
  method: string;
  rows_explained: number;
  rows: number;
  truncated: boolean;
  max_rows: number;
  background_rows: number;
}

export interface ExplanationError {
  code: string;
  detail?: string;
}

export interface RaiFeature {
  name: string;
  kind: 'number' | 'choice' | 'other';
  blocked: 'protected' | 'id' | 'other' | null;
  changeable: boolean;
  min?: number;
  max?: number;
  choices?: Array<string | boolean>;
}

export interface BalanceGroup {
  value: string;
  n: number;
  share: number;
  rate: number | null;
}

export interface BalanceColumn {
  column: string;
  protected_like: boolean;
  groups: BalanceGroup[];
  smallest_share: number | null;
  rate_gap: number | null;
  flag: boolean;
}

export interface DataBalance {
  rows: number;
  task: string;
  target:
    | {
        kind: 'classes';
        positive_class: string | null;
        classes: Array<{ value: string; n: number; share: number }>;
        imbalance_ratio: number | null;
      }
    | { kind: 'number'; mean: number | null; p05: number | null; median: number | null; p95: number | null };
  columns: BalanceColumn[];
  flags: string[];
  rate_kind: 'positive_rate' | 'mean_target';
}

export interface FairnessSummary {
  status: 'ok' | 'review' | 'flag' | 'insufficient' | 'not_assessed' | string;
  source?: string;
  attributes?: Array<{ column: string; overall: string; is_model_input: boolean; warnings?: string[] }>;
}

export interface RaiOverview {
  task: 'classification' | 'regression';
  target: string;
  classes: string[] | null;
  holdout_rows: number;
  features: RaiFeature[];
  samples: Array<{ values: Record<string, Scalar>; actual: Scalar }>;
  data_balance: DataBalance;
  fairness: FairnessSummary;
  uplift: { available: boolean; columns: string[]; run_id: string | null; route: string | null };
  monitoring: Array<{
    deployment_id: string;
    endpoint_slug: string;
    window: { granularity: string; window_start: string; metrics: Record<string, number | null>; perf_status: string } | null;
    open_alerts?: number;
  }> | null;
  stored_importance: unknown;
}

export interface ExplainResponse {
  task: string;
  classes: string[] | null;
  explanations: ExplanationItem[];
}

export interface PdpResult {
  feature: string;
  kind: 'number' | 'choice' | 'other';
  class: string | null;
  grid: Scalar[];
  pdp: Array<number | null>;
  ice: Array<Array<number | null>>;
  centered: boolean;
  rows: number;
  ice_rows: number;
}

export interface ImportanceResult {
  class: string | null;
  method: string;
  rows: number;
  features: Array<{ feature: string; mean_abs: number; mean: number; share: number }>;
}

export type CohortCondition =
  | { feature: string; op: 'le' | 'gt'; value: number; missing?: boolean }
  | { feature: string; op: 'in'; values: string[]; more?: number; missing?: boolean };

export interface ErrorCohort {
  node: number;
  conditions: CohortCondition[];
  n: number;
  share: number;
  errors: number;
  error_rate: number;
  coverage: number;
  lift: number;
}

export interface ErrorHeatmap {
  x: string;
  y: string | null;
  x_bins: string[];
  y_bins: string[];
  cells: Array<{ x: number; y: number; n: number; errors: number; error_rate: number | null }>;
}

export interface ErrorAnalysis {
  task: string;
  rows: number;
  errors: number;
  error_rate: number;
  error_definition: { kind: 'misclassified' } | { kind: 'abs_error_above'; threshold: number; source?: string };
  features: string[];
  nodes: unknown[];
  cohorts: ErrorCohort[];
  heatmap?: ErrorHeatmap | null;
}

export type RaiGoal = { class: string } | { op: 'at_least' | 'at_most' | 'about'; value: number };

export interface CounterfactualResult {
  goal: unknown;
  current_prediction: Scalar;
  already: boolean;
  found: boolean;
  truncated: boolean;
  evaluated: number;
  immutable: string[];
  changeable: string[];
  counterfactuals: Array<{
    changes: Array<{ feature: string; from: Scalar; to: Scalar }>;
    n_changes: number;
    prediction: Scalar;
    cost: number;
    text: { en: string; es: string };
  }>;
}

export interface CounterfactualBody {
  row: Record<string, Scalar>;
  goal: RaiGoal;
  immutable?: string[];
  ranges?: Record<string, { min?: number | null; max?: number | null } | { choices: string[] }>;
  max_changes?: number;
  count?: number;
}

const base = (runId: string, trialId: string) =>
  `/runs/${encodeURIComponent(runId)}/trials/${encodeURIComponent(trialId)}/rai`;

export const raiApi = {
  overview: (runId: string, trialId: string) =>
    api.get<RaiOverview>(base(runId, trialId)).then((r) => r.data),
  explain: (
    runId: string,
    trialId: string,
    body: { rows?: Array<Record<string, Scalar>>; sample_indexes?: number[]; class?: string; method?: string; top?: number },
  ) => api.post<ExplainResponse>(`${base(runId, trialId)}/explain`, body).then((r) => r.data),
  pdp: (
    runId: string,
    trialId: string,
    body: { feature: string; class?: string; grid_points?: number; ice_rows?: number; centered?: boolean },
  ) => api.post<PdpResult>(`${base(runId, trialId)}/pdp`, body).then((r) => r.data),
  importance: (runId: string, trialId: string, cls?: string) =>
    api
      .get<ImportanceResult>(`${base(runId, trialId)}/importance`, { params: cls ? { class: cls } : undefined })
      .then((r) => r.data),
  errorAnalysis: (
    runId: string,
    trialId: string,
    body: { max_depth?: number; features?: string[]; heat_x?: string; heat_y?: string } = {},
  ) => api.post<ErrorAnalysis>(`${base(runId, trialId)}/error-analysis`, body).then((r) => r.data),
  counterfactuals: (runId: string, trialId: string, body: CounterfactualBody) =>
    api.post<CounterfactualResult>(`${base(runId, trialId)}/counterfactuals`, body).then((r) => r.data),
  scorecardPath: (runId: string, trialId: string, lang: 'en' | 'es') =>
    `${base(runId, trialId)}/scorecard.pdf?lang=${lang}`,
  scorecardPdf: (runId: string, trialId: string, lang: 'en' | 'es') =>
    fetchFile(`${base(runId, trialId)}/scorecard.pdf?lang=${lang}`),
};
