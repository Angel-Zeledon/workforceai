/** Shapes of the validation report API (`/validation-reports`, see services/api valreport). */

export type Light = 'green' | 'amber' | 'red' | 'grey';
export type ReportKind = 'validation' | 'monitoring';
export type ReportStatus = 'draft' | 'final';

export const TEXT_KEYS = [
  'scope',
  'purpose',
  'methodology_notes',
  'limitations',
  'assumptions',
  'conclusion',
] as const;
export type TextKey = (typeof TEXT_KEYS)[number];

export const TEST_KEYS = [
  'auc',
  'ks',
  'pr_auc_lift',
  'auc_drop',
  'calibration',
  'calibration_ratio',
  'rank_ordering',
  'psi_score',
  'csi_max',
  'segment_auc_min',
  'sensitivity_max',
  'override_rate',
  'r2',
  'r2_drop',
  'segment_mae_ratio',
] as const;
export type TestKey = (typeof TEST_KEYS)[number];

export const REASONS = [
  'one_class_only',
  'not_measurable',
  'no_out_of_time_sample',
  'no_out_of_time_rows',
  'no_holdout_rows',
  'not_enough_bands',
  'no_expected_rate',
  'not_enough_rows',
  'no_inputs_compared',
  'no_segments_chosen',
  'segments_too_small',
  'no_numeric_drivers',
  'no_override_data',
  'no_decision_rule',
  'not_enough_outcomes',
] as const;
export type Reason = (typeof REASONS)[number];

export interface Limit {
  direction: 'higher' | 'lower';
  green: number;
  amber: number;
}

export interface TestRow extends Limit {
  key: TestKey;
  value: number | null;
  light: Light;
  reason: Reason | null;
  gini?: number;
  column?: string;
  group?: string;
  reference?: number;
  current?: number;
  ratio?: number;
}

export interface Band {
  band: number;
  score_from: number | null;
  score_to: number | null;
  n: number;
  positives: number;
  expected_rate: number | null;
  observed_rate: number | null;
  binomial_p: number | null;
  flag: boolean;
}

export interface Decile {
  decile: number;
  score_from: number | null;
  score_to: number | null;
  n: number;
  rate: number | null;
  mean_score: number | null;
  break: boolean;
}

export interface PsiTable {
  psi: number;
  bins: { bin: string; dev_share: number; cur_share: number; contribution: number }[];
}

export interface SegmentGroup {
  group: string;
  n: number;
  measured: boolean;
  rate?: number | null;
  auc?: number | null;
  ks?: number | null;
  mean_actual?: number | null;
  mae?: number | null;
}

export interface SensitivityDriver {
  column: string;
  mean_change_up?: number | null;
  mean_change_down?: number | null;
  decision_flips_up?: number | null;
  decision_flips_down?: number | null;
  effect?: number | null;
}

export type Performance = Record<string, number | null>;

export interface Results {
  version: number;
  kind: ReportKind;
  computed_at: string;
  task: 'classification' | 'regression';
  model: {
    name?: string;
    algorithm?: string;
    target?: string;
    positive_class: string | null;
    decision_threshold: number | null;
    artifact_sha256?: string | null;
  };
  data: {
    samples: { sample: string; rows: number; target_rate?: number | null; target_mean?: number | null; period?: { from: string; to: string } }[];
    missing: { column: string; missing: number }[];
    exclusions: Record<string, number>;
    live?: Record<string, unknown>;
  };
  performance: { holdout?: Performance | null; out_of_time?: Performance | null; current?: Performance | null };
  calibration: { bands: Band[]; hl_chi2?: number | null; hl_p?: number | null } | null;
  rank_ordering: { deciles: Decile[]; breaks: number } | null;
  stability: {
    score: PsiTable | null;
    variables: { column: string; psi: number }[];
    comparison: string;
  };
  segments: { column: string; grouping: string; groups: SegmentGroup[] }[];
  sensitivity: { drivers: SensitivityDriver[]; threshold: number | null } | null;
  override: { rate: number | null; rows?: number } | null;
  thresholds: Record<string, Limit>;
  tests: TestRow[];
  overall: Light;
}

export interface ReportConfig {
  positive_class?: string;
  oot_data_source_id?: string;
  oot_target_column?: string;
  segment_columns?: string[];
  date_column?: string;
  thresholds?: Record<string, { green: number; amber: number }>;
}

export interface ReportSummary {
  id: string;
  kind: ReportKind;
  status: ReportStatus;
  version: number;
  title: string | null;
  trial_id: string | null;
  deployment_id: string | null;
  artifact_sha256: string | null;
  overall: Light | null;
  computed_at: string | null;
  created_at: string | null;
  created_by: string | null;
  finalized_at: string | null;
  finalized_by: string | null;
  content_sha256: string | null;
  integrity_ok: boolean | null;
  lights?: Record<Light, number>;
}

export interface Report extends ReportSummary {
  texts: Record<TextKey, string | null>;
  config: ReportConfig;
  results: Results | null;
  /** The computation in flight, or a failure newer than the results (drafts only). */
  job?: ReportJob | null;
}

export const JOB_PHASES = ['queued', 'loading', 'out_of_time', 'live', 'tests', 'saving', 'done', 'cancelled'] as const;
export type JobPhase = (typeof JOB_PHASES)[number];
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

/** A background computation of a report (`POST .../run` answers 202 with one). */
export interface ReportJob {
  id: string;
  mode: 'validation' | 'monitoring';
  report_id: string | null;
  deployment_id: string | null;
  status: JobStatus;
  progress: { phase: string; done: number; total: number };
  error: { code: string | null; message: string; params: Record<string, unknown> } | null;
  result: { report_id: string; overall: Light | null } | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export const jobActive = (j: ReportJob | null | undefined): boolean =>
  !!j && (j.status === 'queued' || j.status === 'running');

export interface ReportOptions {
  supported: boolean;
  reason: string | null;
  reason_params?: Record<string, unknown>;
  task?: 'classification' | 'regression';
  target?: string;
  classes?: string[] | null;
  default_positive_class?: string | null;
  decision_threshold?: number | null;
  date_column?: string | null;
  columns?: { column: string; kind: string; n_unique: number; is_input: boolean }[];
  thresholds: Record<string, Limit>;
  tests: { classification: TestKey[]; regression: TestKey[] };
  max_segment_columns: number;
  max_text: number;
  data_sources: { id: string; name: string; kind: string }[];
}

export interface TrialReports {
  items: ReportSummary[];
  options: ReportOptions;
  can_write: boolean;
}

export interface MonitoringSettings {
  enabled: boolean;
  cadence: 'monthly' | 'quarterly';
  source: 'outcomes' | 'data_source';
  data_source_id: string | null;
  target_column: string | null;
  decision_column: string | null;
  positive_class: string | null;
  lookback_days: number;
  notify: boolean;
  thresholds: Record<string, { green: number; amber: number }>;
  last_run_at?: string | null;
  last_status?: string | null;
  schedule_id?: string | null;
}

export interface DeploymentReports {
  items: ReportSummary[];
  options: ReportOptions | null;
  model: { run_id: string; trial_id: string; name: string } | null;
  monitoring: MonitoringSettings;
  /** The "make a report now" computation in flight, or a failure newer than the last report. */
  monitoring_job?: ReportJob | null;
  can_write: boolean;
  can_admin: boolean;
}
