/**
 * Model monitoring of a deployment: settings, windows, alerts, real answers
 * (ground truth) and sampled explanations.
 *
 * Contract: services/api/pycaret_server/api/model_monitor.py
 */
import { api } from '@/api/client';
import type { ExplanationItem } from '@/api/rai';

export type Granularity = 'hour' | 'day' | 'week';
export type MonitorComparator = 'gt' | 'gte' | 'lt' | 'lte';
export type MonitorChannelKind = 'slack' | 'email' | 'webhook';
export type MonitorFamily =
  | 'volume'
  | 'quality'
  | 'prediction_drift'
  | 'input_drift'
  | 'attribution_drift'
  | 'text_drift'
  | 'embedding_drift'
  | 'performance'
  | 'custom';

export interface MonitorChannel {
  kind: MonitorChannelKind;
  /** slack: { webhook_url }, email: { to: string[] }, webhook: { url }. */
  config: Record<string, unknown>;
}

export interface MonitorRule {
  id?: string;
  name: string;
  metric: string;
  comparator: MonitorComparator;
  threshold: number;
  recovery_threshold: number | null;
  breach_windows: number;
  clear_windows: number;
  channels: MonitorChannel[];
  retrain: boolean;
  enabled: boolean;
}

export interface CustomMetric {
  name: string;
  formula: string;
}

export type MonitorBaseline =
  | { kind: 'training' }
  | { kind: 'reference_window'; start: string; end: string };

export interface MonitorConfig {
  enabled: boolean;
  granularity: Granularity;
  lookback_windows: number;
  baseline: MonitorBaseline;
  label_delay_hours: number;
  min_labelled: number;
  min_rows: number;
  segments: string[];
  /** Text inputs watched for length / vocabulary drift (at most 5). */
  text_columns?: string[];
  /** Embedding inputs (a list of numbers per row) watched for centroid / MMD drift (at most 5). */
  embedding_columns?: string[];
  custom_metrics: CustomMetric[];
  rules: MonitorRule[];
  explain_sample_rate: number;
  explain_max_per_day: number;
}

export interface CatalogEntry {
  metric: string;
  family: MonitorFamily;
  needs_labels: boolean;
}

export interface MonitorLimits {
  max_segments: number;
  max_custom_metrics: number;
  max_rules: number;
  max_lookback_windows: number;
  max_label_delay_hours: number;
  max_explain_sample_rate: number;
  max_explain_per_day: number;
  max_logs_per_window: number;
  ground_truth_max_per_call: number;
  formula_max_length: number;
}

export interface MonitorState {
  deployment_id: string;
  configured: boolean;
  config: MonitorConfig;
  task: 'classification' | 'regression' | string | null;
  catalog: CatalogEntry[];
  limits: MonitorLimits;
  baseline: {
    kind: string | null;
    rows: number | null;
    built_at: string | null;
    fallback: boolean;
    has_attribution: boolean;
  } | null;
  schedule: { id: string; enabled: boolean; interval_seconds: number | null } | null;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  open_alerts: number;
}

export type PerfStatus = 'final' | 'provisional' | 'insufficient' | 'none';

export interface FeatureQuality {
  psi?: number;
  missing_increase?: number;
  out_of_range_rate?: number;
  new_category_rate?: number;
  type_violation_rate?: number;
  [k: string]: unknown;
}

export interface SegmentLevel {
  level: string;
  n: number;
  positive_rate?: number;
  prediction_mean?: number | null;
  n_labelled: number;
  metric?: string;
  value?: number | null;
}

export interface WindowDetails {
  rows?: number;
  positive_class?: string | null;
  prediction?: {
    n: number;
    mean?: number;
    baseline_mean?: number | null;
    shares?: Record<string, number>;
    baseline_shares?: Record<string, number>;
  };
  features?: Record<string, FeatureQuality>;
  top_drift?: string[];
  schema?: {
    rows_with_inputs: number;
    missing_columns: Record<string, number>;
    unknown_columns: Record<string, number>;
  };
  performance?: { status: PerfStatus; final_at: string; n_labelled: number; [k: string]: unknown };
  segments?: Record<string, SegmentLevel[]>;
  attribution?: { current: Record<string, number>; baseline: Record<string, number> };
  custom?: Record<string, number | null>;
}

export interface MonitorWindow {
  id: string;
  granularity: Granularity;
  window_start: string;
  window_end: string;
  status: 'open' | 'closed' | string;
  perf_status: PerfStatus;
  n_logs: number;
  n_rows: number;
  n_labelled: number;
  metrics: Record<string, number | null | undefined>;
  details?: WindowDetails;
}

export type MonitorAlertStatus = 'open' | 'acknowledged' | 'resolved';

export interface MonitorAlert {
  id: string;
  deployment_id: string;
  rule_id: string;
  rule_name: string;
  metric: string;
  comparator: MonitorComparator;
  threshold: number;
  status: MonitorAlertStatus;
  last_value: number | null;
  occurrences: number;
  first_window_start: string | null;
  last_window_start: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  acknowledged_at: string | null;
  resolved_at: string | null;
  notifications: Record<string, unknown>;
  retrain: boolean;
}

export interface MonitorRunResult {
  status?: string;
  error?: string;
  computed?: number;
  [k: string]: unknown;
}

export interface FormulaCheck {
  ok: boolean;
  metrics: string[];
  columns: string[];
  uses_labels: boolean;
  preview: number | null;
  preview_window_start: string | null;
}

export interface GroundTruthItem {
  prediction_id: string;
  value: string | number | boolean;
  observed_at?: string;
}

export interface GroundTruthSummary {
  total: number;
  last_received_at: string | null;
  logged_calls: number;
  recent_windows: Array<{
    window_start: string;
    n_rows: number;
    n_labelled: number;
    label_coverage: number | null;
    perf_status: PerfStatus;
  }>;
  id_format: string;
}

export interface StoredExplanation {
  id: string;
  prediction_id: string | null;
  method: string;
  class: string | null;
  base_value: number;
  value: number;
  contributions: Record<string, number>;
  created_at: string | null;
}

const d = (id: string) => `/deployments/${encodeURIComponent(id)}`;

export const modelMonitorApi = {
  get: (id: string) => api.get<MonitorState>(`${d(id)}/model-monitor`).then((r) => r.data),
  save: (id: string, config: MonitorConfig) =>
    api.put<MonitorState>(`${d(id)}/model-monitor`, config).then((r) => r.data),
  run: (id: string, rebuildBaseline = false) =>
    api
      .post<MonitorRunResult>(`${d(id)}/model-monitor/run`, null, {
        params: rebuildBaseline ? { rebuild_baseline: true } : undefined,
      })
      .then((r) => r.data),
  windows: (id: string, opts: { granularity?: Granularity; limit?: number; details?: boolean } = {}) =>
    api
      .get<{ granularity: Granularity; windows: MonitorWindow[] }>(`${d(id)}/model-monitor/windows`, {
        params: opts,
      })
      .then((r) => r.data),
  alerts: (id: string, status?: MonitorAlertStatus) =>
    api
      .get<{ alerts: MonitorAlert[] }>(`${d(id)}/model-monitor/alerts`, { params: status ? { status } : undefined })
      .then((r) => r.data.alerts),
  acknowledge: (alertId: string) =>
    api.post<MonitorAlert>(`/monitor-alerts/${encodeURIComponent(alertId)}/acknowledge`).then((r) => r.data),
  validateFormula: (id: string, formula: string) =>
    api.post<FormulaCheck>(`${d(id)}/model-monitor/validate-formula`, { formula }).then((r) => r.data),
  groundTruthSummary: (id: string) =>
    api.get<GroundTruthSummary>(`${d(id)}/ground-truth/summary`).then((r) => r.data),
  explanations: (id: string, limit = 50) =>
    api
      .get<{ items: StoredExplanation[]; mean_abs: Array<{ feature: string; mean_abs: number }> }>(
        `${d(id)}/explanations`,
        { params: { limit } },
      )
      .then((r) => r.data),
  explain: (
    id: string,
    body: { rows: Array<Record<string, unknown>>; class?: string; method?: string; top?: number },
  ) =>
    api
      .post<{ explanations: ExplanationItem[]; features: string[]; task: string }>(`${d(id)}/explain`, body)
      .then((r) => r.data),
};
