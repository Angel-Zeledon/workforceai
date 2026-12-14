/** Feature store payloads (see services/api/pycaret_server/api/feature_store.py). */

export type FeatureDtype = 'int' | 'float' | 'string' | 'bool' | 'timestamp';
export type FreshnessState = 'off' | 'never' | 'fresh' | 'stale';
export type OnlineStatus = 'found' | 'missing' | 'expired' | 'no_key';

export interface FeatureSpec {
  name: string;
  dtype: FeatureDtype;
  description?: string | null;
}

export interface FeatureFreshness {
  state: FreshnessState;
  last_materialized_at: string | null;
  newest_event_at: string | null;
  age_seconds: number | null;
  expected_every_seconds: number | null;
  last_status: string | null;
  last_error_code: string | null;
  /** Values of the error sentence (e.g. `rows`, `used`, `cap` of a limit). */
  last_error_params?: Record<string, unknown> | null;
}

export interface FeatureSchedule {
  job_id: string;
  enabled: boolean;
  every_minutes?: number;
  cron?: string;
  last_run_at: string | null;
  last_status: string | null;
}

export interface NumericFeatureStats {
  kind: 'numeric';
  dtype: FeatureDtype | null;
  count: number;
  nulls: number;
  null_share: number;
  distinct: number;
  min: number | null;
  max: number | null;
  mean: number | null;
  std: number | null;
  quantiles: Record<string, number | null>;
}

export interface CategoricalFeatureStats {
  kind: 'categorical';
  dtype: FeatureDtype | null;
  count: number;
  nulls: number;
  null_share: number;
  distinct: number;
  top: { value: string; count: number }[];
}

export type FeatureStatsEntry = NumericFeatureStats | CategoricalFeatureStats;

export interface FeatureDriftEntry {
  psi?: number | null;
  drifted: boolean;
  [key: string]: unknown;
}

export interface FeatureDrift {
  threshold: number;
  features: Record<string, FeatureDriftEntry>;
  drifted: string[];
}

export interface FeatureViewStats {
  rows: number;
  features: Record<string, FeatureStatsEntry>;
  drift?: FeatureDrift | null;
}

export interface FeatureView {
  id: string;
  workspace_id: string;
  project_id: string | null;
  name: string;
  version: number;
  is_latest: boolean;
  description: string | null;
  owner_id: string | null;
  owner_name: string | null;
  tags: string[];
  data_source_id: string | null;
  data_source_name: string | null;
  entity_keys: string[];
  timestamp_column: string | null;
  features: FeatureSpec[];
  ttl_seconds: number | null;
  online_enabled: boolean;
  online_store?: 'db' | 'redis';
  status: 'active' | 'archived';
  online_row_count: number;
  freshness: FeatureFreshness;
  schedule: FeatureSchedule | null;
  drifted_features: string[];
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  /** Only on the detail read. */
  stats?: FeatureViewStats | null;
}

export interface ScheduleInput {
  every_minutes?: number;
  cron?: string;
}

export interface FeatureViewCreate {
  name: string;
  description?: string | null;
  tags?: string[];
  project_id?: string | null;
  owner_id?: string | null;
  data_source_id: string;
  entity_keys: string[];
  timestamp_column?: string | null;
  features?: { name: string; dtype?: FeatureDtype; description?: string | null }[];
  ttl_seconds?: number | null;
  online_enabled?: boolean;
  online_store?: 'db' | 'redis';
  schedule?: ScheduleInput | null;
  materialize?: boolean;
}

export interface FeatureViewPatch {
  description?: string | null;
  tags?: string[];
  owner_id?: string | null;
  status?: 'active' | 'archived';
  ttl_seconds?: number | null;
  online_enabled?: boolean;
  online_store?: 'db' | 'redis';
  schedule?: ScheduleInput | null;
  clear_schedule?: boolean;
  reset_baseline?: boolean;
  materialize?: boolean;
  features?: { name: string; dtype?: FeatureDtype; description?: string | null }[];
  entity_keys?: string[];
  timestamp_column?: string | null;
}

export interface FeatureMaterialization {
  id: string;
  feature_view_id: string;
  trigger: string;
  status: 'running' | 'ok' | 'error';
  rows_read: number | null;
  rows_written: number | null;
  rows_deleted: number | null;
  error_code: string | null;
  error_params?: Record<string, unknown> | null;
  started_at: string | null;
  finished_at: string | null;
  drift: FeatureDrift | null;
}

export interface FeatureViewCreated extends FeatureView {
  /** Present when the create asked to publish the values right away. */
  materialization?: FeatureMaterialization;
}

export interface MaterializeResult {
  materialization: FeatureMaterialization;
  feature_view: FeatureView;
}

export interface FeatureStatsResponse {
  feature_view_id: string;
  computed_at: string | null;
  stats: { rows: number; features: Record<string, FeatureStatsEntry> } | null;
  drift: FeatureDrift | null;
  baseline_values: Record<string, number>;
}

export interface OnlineResult {
  entity: Record<string, unknown>;
  status: OnlineStatus;
  values: Record<string, unknown> | null;
  event_at?: string | null;
}

export interface OnlineResponse {
  feature_view_id: string;
  name: string;
  version: number;
  freshness: FeatureFreshness;
  results: OnlineResult[];
}

export interface FeatureLineage {
  feature_view: string;
  versions: number[];
  training_sets: {
    id: string;
    name: string;
    versions: number[];
    features: string[];
    data_source_id: string | null;
    created_at: string | null;
  }[];
  datasets: { id: string; name: string }[];
  experiments: { id: string; name: string; project_id: string }[];
  pipeline_specs: { id: string; name: string; experiment_id: string }[];
  runs: { id: string; experiment_id: string; status: string }[];
  models: { id: string; name: string; version: number | null; run_id: string | null }[];
  deployments: {
    id: string;
    endpoint_slug: string;
    status: string;
    uses: ('trained_on' | 'online_lookup')[];
    features: string[];
    versions: number[];
  }[];
}

export interface FeatureRefInput {
  feature_view_id: string;
  /** Empty or missing: every feature of the view. */
  features?: string[];
}

export interface TrainingSetBody {
  name: string;
  project_id?: string | null;
  label_data_source_id: string;
  /** Entity key -> column of the label table (missing: same name). */
  key_map?: Record<string, string>;
  /** Label time column; empty joins the newest values. */
  timestamp_column?: string | null;
  features: FeatureRefInput[];
  /** auto: join in the warehouse when the tables are there; local; warehouse (409 when it cannot). */
  engine?: 'auto' | 'local' | 'warehouse';
}

export interface TrainingSetSummary {
  engine?: 'local' | 'warehouse';
  rows: number;
  rows_without_time: number;
  rows_without_key: number;
  views: {
    feature_view_id: string;
    name: string;
    version: number;
    matched: number;
    renamed: Record<string, string>;
  }[];
}

export interface TrainingSetPreview {
  columns: string[];
  rows: Record<string, unknown>[];
  summary: TrainingSetSummary;
}

export interface TrainingSet {
  id: string;
  workspace_id: string;
  project_id: string | null;
  name: string;
  label_data_source_id: string | null;
  data_source_id: string | null;
  data_source_name?: string | null;
  key_map: Record<string, string>;
  timestamp_column: string | null;
  features: { feature_view_id: string; name: string; version: number; features: string[] }[];
  row_count: number;
  summary: TrainingSetSummary | null;
  created_by: string | null;
  created_at: string | null;
}

export interface FeatureLookup {
  id: string;
  feature_view_id: string;
  feature_view: string | null;
  version: number | null;
  entity_keys: string[];
  features: string[];
  key_map: Record<string, string>;
  freshness: FeatureFreshness | null;
}

export interface FeatureLookupInput {
  feature_view_id: string;
  features?: string[];
  key_map?: Record<string, string>;
}
