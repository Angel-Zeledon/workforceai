/** Predictions and model health as data (``/deployments/{id}/prediction-sink`` and friends). */

export type PredSinkSource = 'batch' | 'schedule' | 'online';
export const PRED_SINK_SOURCES: PredSinkSource[] = ['batch', 'schedule', 'online'];
export const PRED_SINK_MAX_EXTRA_COLUMNS = 10;
/** Connection kinds the server can write predictions to. */
export const PRED_WRITABLE_KINDS = ['postgres', 'redshift', 'mysql', 'sqlserver', 'snowflake', 'bigquery'] as const;

export interface PredSinkLimits {
  max_pred_sinks: number | null;
  max_pred_sink_rows_per_day: number | null;
  max_pred_sink_retention_days: number | null;
  max_pred_sink_destinations: number | null;
}

export interface PredSinkDestination {
  id: string;
  sink_id: string;
  connection_id: string;
  target_table: string;
  mode: 'append' | 'merge';
  keys: string[];
  create_table: boolean;
  enabled: boolean;
  pushed_flush: number;
  last_status: string | null;
  last_error_code: string | null;
  last_error_params: Record<string, unknown> | null;
  last_rows: number | null;
  last_at: string | null;
}

export interface PredSinkOff {
  configured: false;
  table_name: string;
  limits: PredSinkLimits;
  columns: string[];
}

export interface PredSinkOn {
  configured: true;
  id: string;
  deployment_id: string;
  enabled: boolean;
  sources: PredSinkSource[];
  id_column: string | null;
  extra_columns: string[];
  retention_days: number | null;
  effective_retention_days: number;
  table_name: string;
  data_source_id: string | null;
  health_data_source_id: string | null;
  rows_total: number;
  last_sync_at: string | null;
  last_materialized_at: string | null;
  last_error_code: string | null;
  rows_today: number;
  rows_left_today: number | null;
  columns: string[];
  destinations: PredSinkDestination[];
  limits: PredSinkLimits;
}

export type PredSink = PredSinkOff | PredSinkOn;

export interface PredSinkBody {
  enabled?: boolean;
  sources?: PredSinkSource[];
  id_column?: string | null;
  extra_columns?: string[];
  retention_days?: number | null;
}

export interface PredSinkRows {
  columns: string[];
  rows: unknown[][];
}

export type HealthMeasure =
  | 'volume'
  | 'requests'
  | 'errors'
  | 'error_rate'
  | 'latency_p50'
  | 'latency_p95'
  | 'drift_score'
  | 'drift_status'
  | 'cost'
  | 'outcomes'
  | 'outcome_positive_rate';

export const HEALTH_MEASURES: HealthMeasure[] = [
  'volume',
  'requests',
  'errors',
  'error_rate',
  'latency_p50',
  'latency_p95',
  'drift_score',
  'drift_status',
  'cost',
  'outcomes',
  'outcome_positive_rate',
];

export interface HealthRow {
  date: string;
  day: string;
  requests: number;
  rows_scored: number;
  errors: number;
  error_rate: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  drift_score: number | null;
  drift_status: string | null;
  cost: number | null;
  currency: string;
  outcomes: number;
  outcome_positive_rate: number | null;
}

export interface DeploymentHealth {
  deployment_id: string;
  days: number;
  columns: string[];
  rows: HealthRow[];
  kpis: Record<HealthMeasure, number | string | null>;
}

export interface PredDestinationBody {
  connection_id: string;
  target_table: string;
  mode: 'append' | 'merge';
  keys: string[];
  create_table: boolean;
  enabled?: boolean;
}

export interface PredWriteBack {
  connection_id: string;
  kind: string;
  supported: boolean;
  enabled: boolean;
  allowed_schema: string | null;
}

export interface PredSinkListItem {
  id: string;
  deployment_id: string;
  table_name: string;
  enabled: boolean;
  rows_total: number;
}
