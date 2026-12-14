/**
 * Hand-written type mirrors of the pycaret-server Pydantic schemas.
 *
 * These are kept in sync manually while the UI surface is small; once it
 * grows past this file, swap to `npm run gen:api` for generated types.
 */

// ───────────────────────────────────────────────────────────── auth / setup

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface User {
  id: string;
  email: string;
  display_name: string | null;
  is_active: boolean;
  is_superuser: boolean;
  created_at: string;
  email_verified_at?: string | null;
  /** True while the user must verify their email before using the app. */
  email_verification_pending?: boolean;
  /** Temporary demo account (POST /auth/demo); expires at `demo_expires_at`. */
  is_demo?: boolean;
  demo_expires_at?: string | null;
}

export interface SetupStatus {
  is_bootstrapped: boolean;
  user_count: number;
  workspace_count: number;
}

export interface BootstrapRequest {
  email: string;
  password: string;
  display_name?: string | null;
  workspace_name: string;
}

export interface AuthConfig {
  allow_public_signup: boolean;
  terms_version: string;
  /** True when the server has SMTP configured (password reset + notifications). */
  email_enabled?: boolean;
  /** True when new accounts must verify their email (sign-up then answers 202). */
  email_verification_required?: boolean;
  /** True when visitors may start a temporary demo (POST /auth/demo). */
  demo_enabled?: boolean;
  /** True when "Continue with Google" is configured. */
  google_enabled?: boolean;
  /** True when some workspace signs in through its own identity provider (OIDC). */
  sso_enabled?: boolean;
  /** Notebook runtime: 'local' (stub), 'docker' or 'lite' (in the browser). */
  notebook_backend?: string;
  /** Origin serving JupyterLite (lite backend only). */
  notebook_origin?: string | null;
  notebook_max_bytes?: number;
  notebook_sample_max_bytes?: number;
  /** False where registering ONNX models from code is switched off (hosted service). */
  tracking_onnx_enabled?: boolean;
  /** Live co-editing of notebooks is on (WebSocket service). */
  collab_enabled?: boolean;
}

/** `POST /auth/demo`: a signed-in session for a new demo account. */
export interface DemoSession extends TokenPair {
  demo: {
    expires_at: string;
    workspace_id: string;
    project_id: string | null;
    pipeline_spec_id: string | null;
  };
}

/** Sign-up answer while email verification is on (no tokens; sign in next). */
export interface SignupPending {
  detail: string;
  verification_required: true;
}

export interface NotificationPrefs {
  run_finished: boolean;
  run_failed: boolean;
  drift_alert: boolean;
  /** Budget alert emails; absent from older servers (treated as on). */
  cost_alert?: boolean;
}

export interface NotificationPrefsResponse extends NotificationPrefs {
  email_enabled: boolean;
}

export interface SignupRequest {
  email: string;
  password: string;
  display_name?: string;
  accept_terms: true;
}

export interface LoginRequest {
  email: string;
  password: string;
}

// ───────────────────────────────────────────────────────────── workspaces

export interface Workspace {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  created_by: string;
}

export interface Project {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  tags: string[];
  created_at: string;
  created_by: string;
  /** The caller's effective role on this project. */
  my_role?: ProjectRole | null;
  /** Agency mode: the client this project is done for. */
  client_id?: string | null;
}

// ───────────────────────────────────────────────────────────── project roles + comments

export type ProjectRole = 'viewer' | 'editor' | 'owner';

export interface ProjectAccess {
  project_id: string;
  workspace_id: string;
  role: ProjectRole;
  can_edit: boolean;
  can_manage: boolean;
  /** Role for members without an explicit grant; `none` = private projects. */
  default_role: ProjectRole | 'none';
}

export interface ProjectMember {
  user_id: string;
  email: string;
  display_name: string | null;
  /** Token that @-mentions this user in comments. */
  handle: string;
  workspace_role: string;
  explicit_role: ProjectRole | null;
  /** `null` = no access (only when the default role is `none`). */
  role: ProjectRole | null;
  source: 'workspace_admin' | 'explicit' | 'default';
  is_active: boolean;
  /** Role this member gets without an explicit grant (`null` = no access). */
  default_role: ProjectRole | null;
  /** Read-only workspace role (viewer, service account): project viewer at most. */
  workspace_read_only: boolean;
}

export interface ProjectMembers {
  default_role: ProjectRole | 'none';
  items: ProjectMember[];
}

export type CommentTargetType =
  | 'experiment'
  | 'pipeline_spec'
  | 'run'
  | 'registered_model'
  | 'deployment'
  | 'dashboard';

export interface CommentRead {
  id: string;
  /** Null on workspace-level targets (registered models, deployments). */
  project_id: string | null;
  workspace_id?: string;
  target_type: CommentTargetType;
  target_id: string;
  author: { id: string; display_name: string | null; email: string } | null;
  body: string;
  mentions: { user_id: string; display_name: string | null; handle: string }[];
  created_at: string;
  edited_at: string | null;
  can_edit: boolean;
  can_delete: boolean;
}

export interface CommentList {
  items: CommentRead[];
  total: number;
}

// ───────────────────────────────────────────────────────────── experiments + runs

export type TaskType =
  | 'classification'
  | 'regression'
  | 'clustering'
  | 'anomaly'
  | 'time_series';

export interface RunStats {
  total: number;
  succeeded: number;
  failed: number;
  cancelled: number;
  running: number;
  queued: number;
  last_status: RunStatus | null;
  last_finished_at: string | null;
}

export interface Experiment {
  id: string;
  project_id: string;
  name: string;
  task: TaskType;
  target: string | null;
  setup_params: Record<string, unknown>;
  data_source_id: string | null;
  created_at: string;
  created_by: string;
  run_stats: RunStats;
}

export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

/** What kind of training event produced a Trial row.
 *  - ``compare`` — born from a compare_models / search / standalone create.
 *  - ``tuned`` / ``ensembled`` / ``calibrated`` — follow-on action on one source trial.
 *  - ``blended`` / ``stacked`` — follow-on action on multiple source trials.
 *  - ``manual`` — reserved for future hand-uploaded pipelines.
 */
export type TrialKind =
  | 'compare'
  | 'tuned'
  | 'ensembled'
  | 'calibrated'
  | 'blended'
  | 'stacked'
  | 'manual';

/** Per-Trial lifecycle. Phase 0-v2: each Trial is its own scheduled
 *  unit of work. Workers flip a Trial through ``queued → running →
 *  succeeded | failed | cancelled`` independently of every other Trial
 *  in its parent Run. The Run's status is derived from the aggregate. */
export type TrialStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled';

/** Native Phase 0-v2 Trial. Run owns N Trials directly via
 *  ``Trial.run_id`` — each Trial carries its own metrics + artifact +
 *  status. Matches `pycaret_server.api.trials._serialise`. */
export interface Trial {
  id: string;
  run_id: string | null;
  experiment_id: string | null;
  workspace_id: string;
  name: string | null;
  model_id: string;
  kind: TrialKind;
  status: TrialStatus;
  rank: number | null;
  is_best: boolean;
  /** True for the baseline-model reference trial (never a deploy candidate). */
  is_baseline?: boolean;
  metrics: Record<string, number>;
  params: Record<string, unknown>;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  error: string | null;
  /** Machine-readable twin of `error` (translate with `localizeCode`). */
  error_code?: string | null;
  error_params?: Record<string, unknown> | null;
  stored_path: string | null;
  sha256: string | null;
  size_bytes: number | null;
  has_artifact: boolean;
  parent_trial_ids: string[];
  created_by_action_id: string | null;
  fitted_pipeline_id: string | null;
  notes: string | null;
  created_at: string | null;
  updated_at: string | null;
  /** The transformations this model trained with (absent on very old rows). */
  recipe?: TrialRecipe | null;
}

/** What one entry of `TrialRecipe.applied` says (extra fields are ignored). */
export interface AppliedStep {
  kind: 'fill_missing' | 'step' | 'auto_prepare' | 'auto_scale' | 'auto_non_negative' | string;
  columns?: string[];
  type?: string;
  step_id?: string;
  notes?: unknown[];
}

export interface RecipeNote {
  code: string;
  params?: Record<string, unknown>;
}

/** `Trial.recipe`: the transformations a model trained with. */
export interface TrialRecipe {
  mode: 'base' | 'auto' | 'custom' | 'members';
  variant_id?: string | null;
  /** "Base", "Automatic", the variant's name, or a text for ensembles. */
  name?: string;
  steps?: PipelineSpecStep[];
  notes?: RecipeNote[];
  /** What was really fitted, in order; only on newer trials. */
  applied?: AppliedStep[];
  members?: Array<{ trial_id: string; name: string; recipe: TrialRecipe }>;
}

// ─────────────────────────────────────────── Blend / Stack ensembles

export type EnsembleKind = 'blend' | 'stack';

/** `GET /runs/{id}/ensembles/options` — what the results screen may offer. */
export interface EnsembleOptions {
  supported: boolean;
  /** Why ensembles are unavailable for the whole run (task / run status). */
  reason: string | null;
  /** Stable code + params of `reason`; the web localizes them (`runs:ensembles.reason.*`). */
  reason_code?: string | null;
  reason_params?: Record<string, unknown>;
  task: string;
  min_members: number;
  max_members: number;
  /** Classification: soft / hard voting. Regression: average. */
  blend_methods: Array<{ id: string; label: string; description: string }>;
  /** Stacking meta-learners (engine registry ids); first is the default. */
  meta_learners: Array<{ id: string; name: string }>;
  trials: Array<{
    id: string;
    eligible: boolean;
    reason: string | null;
    reason_code?: string | null;
    reason_params?: Record<string, unknown>;
    /** Classification only; null for other tasks. */
    supports_proba: boolean | null;
  }>;
}

/** Body of `POST /runs/{id}/ensembles`. */
export interface EnsembleCreate {
  kind: EnsembleKind;
  trial_ids: string[];
  method?: string;
  meta_learner?: string;
}

// ─────────────────────────────────────────── Phase 4 data catalog

export interface Secret {
  id: string;
  workspace_id: string;
  name: string;
  kind: string;
  last4: string | null;
  created_at: string | null;
  created_by: string;
}

export interface Connection {
  id: string;
  workspace_id: string;
  name: string;
  kind: string;
  config: Record<string, unknown>;
  secret_id: string | null;
  last_tested_at: string | null;
  last_test_status: string | null;
  last_test_error: string | null;
  /**
   * Reason code of a classified test failure (auth_failed, host_unreachable,
   * timeout, database_not_found, permission_denied, unknown); null for other
   * server text such as an invalid-name message, which is shown as sent.
   */
  last_test_error_code?: string | null;
  created_at: string | null;
  created_by: string;
}

export interface Dataset {
  id: string;
  workspace_id: string;
  data_source_id: string;
  version: number;
  name: string | null;
  schema_json: {
    columns: Array<{ name: string; dtype: string; nullable: boolean; sample: unknown }>;
    sample_rows: Array<Record<string, unknown>>;
  } | null;
  row_count: number | null;
  byte_count: number | null;
  snapshot_uri: string | null;
  sample_uri: string | null;
  /** `active` versions are what pipelines read; `held` waits for a person to accept it. */
  status?: 'active' | 'held';
  /** What made the version: manual, schedule, first_use or create. */
  trigger?: string | null;
  schema_changes?: SchemaChange[];
  created_at: string | null;
}

/** A column change between two versions of a data source. */
export interface SchemaChange {
  kind: 'added' | 'removed' | 'renamed' | 'type_changed';
  column: string;
  to_column?: string;
  from?: string;
  to?: string;
}

/** What one refresh did (`POST /data-sources/{id}/refresh`). */
export interface RefreshSummary {
  status: 'unchanged' | 'updated' | 'held';
  changed: boolean;
  first: boolean;
  held: boolean;
  breaking: boolean;
  schema_changes: SchemaChange[];
  rows: number | null;
  previous_rows: number | null;
}

export type RefreshFrequency = 'off' | 'hourly' | 'daily' | 'weekly' | 'custom';

export interface RefreshHistoryRow {
  id: string;
  version: number;
  created_at: string | null;
  row_count: number | null;
  byte_count: number | null;
  columns: number;
  status: 'active' | 'held';
  trigger: string | null;
  schema_changes: SchemaChange[];
  has_file: boolean;
}

export interface RefreshSettings {
  /** Hours a copy may go without a good refresh before it is Stale (null/absent = no limit). */
  freshness_sla_hours?: number | null;
  keep: number;
  schema_policy: 'pause' | 'accept';
  notify: boolean;
  on_change: {
    retrain_deployment_ids: string[];
    rerun_pipeline_ids: string[];
    drift_check: boolean;
  };
}

/** `GET /data-sources/{id}/auto-refresh`. */
export interface AutoRefreshState {
  data_source_id: string;
  refreshable: boolean;
  reason: string | null;
  last_refreshed_at: string | null;
  last_checked_at: string | null;
  last_status: 'ok' | 'error' | null;
  last_error_code: string | null;
  failures_in_a_row: number;
  schedule: {
    id: string;
    enabled: boolean;
    frequency: RefreshFrequency;
    hour: number | null;
    weekday: number | null;
    schedule: { cron?: string; interval_seconds?: number };
    next_run_at: string | null;
    last_run_at: string | null;
    last_status: string | null;
  } | null;
  settings: RefreshSettings;
  held: RefreshHistoryRow | null;
  history: RefreshHistoryRow[];
  linked: {
    pipelines: { id: string; name: string; version: number; project_id: string | null }[];
    deployments: { id: string; slug: string; status: string; has_retrain_schedule: boolean }[];
  };
}

export interface AutoRefreshBody {
  /** 1..8760, or null to remove the limit; leave out to keep what is saved. */
  freshness_sla_hours?: number | null;
  frequency: 'off' | 'hourly' | 'daily' | 'weekly';
  hour?: number;
  weekday?: number;
  keep?: number;
  schema_policy?: 'pause' | 'accept';
  notify?: boolean;
  on_change?: Partial<RefreshSettings['on_change']>;
}

export interface LineageEdge {
  id: string;
  source: { kind: string; id: string };
  target: { kind: string; id: string };
  relation: string;
  metadata: Record<string, unknown> | null;
  created_at: string | null;
}

// ─────────────────────────────────────────── Phase 5 Git

export type GitProvider = 'github' | 'gitlab' | 'gitea' | 'bitbucket';

export interface GitRepository {
  id: string;
  workspace_id: string;
  project_id: string | null;
  provider: GitProvider;
  url: string;
  default_branch: string;
  path_prefix: string | null;
  secret_id: string | null;
  enabled: boolean;
  auto_publish: boolean;
  last_push_at: string | null;
  last_push_status: string | null;
  last_push_sha: string | null;
  last_push_error: string | null;
  /** `git_no_token` / `git_commit_failed` / `git_push_failed` / `git_publish_failed`. */
  last_push_error_code?: string | null;
  created_at: string | null;
  created_by: string;
}

export interface PublishResult {
  ok: boolean;
  sha?: string | null;
  error?: string | null;
  error_code?: string | null;
}

// ─────────────────────────────────────────── Phase 7 model registry

export type RegisteredModelVersionStatus = 'staging' | 'production' | 'archived';

export interface RegisteredModel {
  id: string;
  workspace_id: string;
  project_id: string | null;
  name: string;
  description: string | null;
  current_version_id: string | null;
  /** Version number of `current_version_id` (e.g. 3), when set. */
  current_version?: number | null;
  tags: string[];
  owner_user_id: string | null;
  created_at: string | null;
  created_by: string;
}

export interface RegisteredModelVersion {
  id: string;
  registered_model_id: string;
  version: number;
  run_id: string | null;
  trial_id: string | null;
  stored_path: string;
  sha256: string | null;
  size_bytes: number | null;
  params: Record<string, unknown>;
  metrics: Record<string, number>;
  status: RegisteredModelVersionStatus;
  promoted_by: string | null;
  promoted_at: string | null;
  notes: string | null;
  created_at: string | null;
  /** False for a version made from files logged from code: downloadable, never deployed here. */
  deployable?: boolean;
  logged_model_id?: string | null;
  source?: string | null;
  /** Format / framework / task of a model imported from a file (`source === 'upload'`). */
  kv_tags?: Record<string, string>;
}

// ─────────────────────────────────────────── Phase 10 monitoring

export type AlertComparator = 'gt' | 'gte' | 'lt' | 'lte' | 'eq';
export type AlertDestination = 'slack' | 'email' | 'webhook';

export interface AlertRule {
  id: string;
  workspace_id: string;
  deployment_id: string | null;
  name: string;
  metric: string;
  comparator: AlertComparator;
  threshold: number;
  window_seconds: number;
  destination_kind: AlertDestination;
  destination_config: Record<string, unknown>;
  enabled: boolean;
  last_fired_at: string | null;
  last_status: string | null;
  last_error: string | null;
  created_at: string | null;
  created_by: string;
}

export interface MetricPoint {
  metric: string;
  ts: string;
  value: number;
  count: number;
  extra: Record<string, unknown> | null;
}

// ─────────────────────────────────────────── Phase 12 governance

export type ApprovalStatus =
  | 'pending'
  | 'approved'
  | 'rejected'
  | 'executed'
  | 'cancelled';

export interface ApprovalWorkflow {
  id: string;
  workspace_id: string;
  target_kind: string;
  target_id: string | null;
  action: string;
  status: ApprovalStatus;
  required_approvals: number;
  approvals: Array<{
    user_id: string;
    approved_at?: string;
    rejected_at?: string;
    comment?: string | null;
  }>;
  request_payload: Record<string, unknown> | null;
  requested_by: string;
  created_at: string | null;
  updated_at: string | null;
}

// ─────────────────────────────────────────── Phase 14 queue admin

export interface QueueRow {
  name: string;
  queued: number;
  running: number;
  succeeded: number;
  failed: number;
  cancelled: number;
  recent_throughput_1h: number;
}

export interface WorkerRow {
  worker_id: string;
  running_jobs: number;
  last_lock_at: string | null;
}

// ─────────────────────────────────────────── Phase 8 notebook runtime

export interface Notebook {
  id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  path: string | null;
  kernel: string;
  object_uri: string | null;
  description: string | null;
  last_executed_at: string | null;
  last_modified_at: string | null;
  tags: string[];
  created_at: string | null;
  created_by: string;
  /** Who saved the stored bytes last; null before the first save. */
  last_modified_by: string | null;
}

/** `GET /notebooks/{id}/content`: the ipynb plus the digest to send back on save. */
export interface NotebookContent {
  notebook_id: string;
  content: Record<string, unknown>;
  sha256: string | null;
  last_modified_at: string | null;
  created_by: string;
  last_modified_by: string | null;
}

export interface NotebookSaved {
  notebook_id: string;
  size_bytes: number;
  sha256: string;
  last_modified_at: string;
  last_modified_by: string;
}

/** CSV bytes handed to a browser notebook by "Add data". */
export interface NotebookDataSample {
  bytes: ArrayBuffer;
  rows: number;
  truncated: boolean;
}

export type NotebookSessionStatus =
  | 'starting'
  | 'running'
  | 'stopping'
  | 'stopped'
  | 'failed';

export interface NotebookSessionRow {
  id: string;
  workspace_id: string;
  notebook_id: string;
  user_id: string;
  status: NotebookSessionStatus;
  container_id: string | null;
  port: number | null;
  started_at: string | null;
  last_active_at: string | null;
  stopped_at: string | null;
  idle_timeout_seconds: number;
  cpu_limit: number | null;
  memory_mb_limit: number | null;
  error: string | null;
}

/** Returned by `POST /notebooks/{id}/sessions` — token + iframe URL
 *  only surface here so the frontend embeds the session safely. */
export interface NotebookSessionStart extends NotebookSessionRow {
  url: string;
  token: string;
}

// ─────────────────────────────────────────── Phase 11 statistical computing

export type AnalysisKind =
  | 'ttest'
  | 'welch_ttest'
  | 'paired_ttest'
  | 'mannwhitney'
  | 'anova_oneway'
  | 'kruskal'
  | 'chi2'
  | 'ols'
  | 'kaplan_meier'
  | 'logrank'
  | 'cox_ph'
  | 'arima'
  | 'prophet';

export interface Analysis {
  id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  description: string | null;
  kind: AnalysisKind;
  params: Record<string, unknown>;
  data_source_id: string | null;
  created_at: string | null;
  created_by: string;
}

/** Uniform result envelope every analysis procedure returns. */
export interface AnalysisResult {
  test_statistic: number | null;
  p_value: number | null;
  effect_size: number | null;
  effect_size_name: string | null;
  ci_low: number | null;
  ci_high: number | null;
  table: Array<Record<string, unknown>>;
  interpretation: string;
  /** Language-neutral reading (see `analysisInterpretation`); absent on old results. */
  interpretation_code?: string | null;
  interpretation_params?: Record<string, number | string>;
  figure: PlotlyFigure | null;
  extra: Record<string, unknown>;
}

export interface AnalysisRunResponse {
  analysis_id: string;
  run_id: string;
  duration_ms: number;
  result: AnalysisResult;
}

export interface AnalysisRunRecord {
  run_id: string;
  status: string;
  started_at: string | null;
  duration_ms: number | null;
  metrics: AnalysisResult;
  params: Record<string, unknown>;
}

export interface Run {
  id: string;
  experiment_id: string;
  project_id: string | null;
  workspace_id: string | null;
  status: RunStatus;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  error: string | null;
  /** Stable code + params for `error` (`runs:failure.<code>`). */
  error_code?: string | null;
  error_params?: Record<string, unknown> | null;
  leaderboard: Record<string, unknown>[] | null;
  metrics_summary: Record<string, unknown> | null;
  snapshot: Record<string, unknown> | null;
  created_at: string;
  created_by: string;
  pipeline_spec_id?: string | null;
  pipeline_spec_version?: number | null;
  /** Metric the trials were ranked by; null for older runs or when none applied. */
  ranked_by?: string | null;
  /** `"code"` for a run logged from the user's own code; absent for AutoML runs. */
  source?: string | null;
  /** Name given by the code that logged the run. */
  tracking_name?: string | null;
}

export interface RunEvent {
  id: string;
  run_id: string;
  kind: string;
  message: string | null;
  payload: Record<string, unknown> | null;
  duration_ms: number | null;
  emitted_at: string;
}

// ───────────────────────────────────────────────────────── engine introspection

/** One parameter descriptor in the engine's setup-params schema. */
export type ParamKind = 'bool' | 'int' | 'float' | 'enum' | 'column' | 'string';

export interface SetupParam {
  name: string;
  kind: ParamKind;
  default: unknown;
  description: string;
  choices: string[] | null;
  minimum: number | null;
  maximum: number | null;
  required: boolean;
  group: string;
}

export interface SetupParamSchema {
  task: TaskType;
  parameters: SetupParam[];
  /** Group labels in display order. */
  groups: string[];
}

/** Why an algorithm gets different automatic transformations. */
export type TraitReason =
  | 'distance_based'
  | 'margin_based'
  | 'gradient_based'
  | 'regularised'
  | 'tree_splits'
  | 'scale_free'
  | 'non_negative_input'
  | 'not_assessed';

export interface ModelTraits {
  scale_sensitive: boolean;
  tree_based: boolean;
  needs_non_negative: boolean;
  handles_categorical_natively: boolean;
  handles_missing_natively: boolean;
  reason: TraitReason | string;
  /** Forecasting: reads the extra columns (holidays, promotions). */
  uses_exogenous?: boolean;
}

export interface ModelCard {
  id: string;
  name: string;
  task: TaskType;
  description: string;
  library: string;
  gpu_enabled: boolean;
  is_turbo: boolean;
  is_available: boolean;
  hyperparameters: ModelParameterCard[];
  tags: string[];
  family: string;
  /** What the algorithm needs from its inputs (drives the Automatic recipe). */
  traits?: ModelTraits;
  /** Search methods this server can run; only sent by `GET /describe/models/{id}`. */
  tuning_methods?: Exclude<TuningMethod, 'none'>[];
  /** Limits and defaults of the tuning controls; only sent by `GET /describe/models/{id}`. */
  tuning_limits?: TuningLimits;
  /** Discrete option count per searchable parameter (grid size = their product); only sent by `GET /describe/models/{id}`. */
  tuning_grid?: { sizes: Record<string, number> };
  /** The optimization engine's default search space for this model; only sent by `GET /describe/models/{id}`. */
  hpo_space?: HpoParam[];
}

/** An integer tuning setting: its default and inclusive range. */
export interface TuningLimit {
  default: number;
  min: number;
  max: number;
}

/** Server tuning limits (`pycaret_server/tuning_limits.py`); the UI keeps no copy. */
export interface TuningLimits {
  /** Grid search is refused above this many combinations. */
  max_grid_combinations: number;
  /** Random-search iterations an oversize grid falls back to. */
  grid_fallback_iter: number;
  /** Random-search iterations. */
  n_iter: TuningLimit;
  folds: TuningLimit;
  /** Bayesian (optuna) trial budget. */
  n_trials: TuningLimit;
  /** Bayesian (optuna) wall-clock timeout, in seconds. */
  timeout_s: TuningLimit;
}

/** Plain-English note on a hyperparameter; the shape depends on `kind`. */
export type ParameterEffect = (
  | { kind: 'numeric'; increase: string; decrease: string }
  | { kind: 'choice'; options: Record<string, string> }
  | { kind: 'toggle'; on: string; off: string }
  | { kind: 'note'; text: string }
) & {
  /** When the parameter applies at all, e.g. "solver is sgd". */
  condition?: string;
};

/** One estimator hyperparameter, as `ParameterCard.to_dict()` emits it. */
export interface ModelParameterCard {
  name: string;
  kind: string;
  default: unknown;
  description: string;
  choices: unknown[] | null;
  minimum: number | null;
  maximum: number | null;
  required: boolean;
  group: string;
  long_description: string;
  valid_range: string | null;
  effect: ParameterEffect | null;
}

export interface MetricCard {
  id: string;
  name: string;
  task: TaskType;
  greater_is_better: boolean;
  description: string;
  is_default: boolean;
  is_available: boolean;
}

// ───────────────────────────────────────────────────────── create-experiment form

/** Payload for POST /projects/:id/experiments. */
export interface ExperimentCreate {
  name: string;
  task: TaskType;
  target?: string | null;
  setup_params?: Record<string, unknown>;
  data_source_id?: string | null;
}

// ───────────────────────────────────────────────────────────── data sources

export type DataSourceKind =
  | 'csv_upload'
  | 'excel_upload'
  | 'parquet_upload'
  | 'derived'
  | 's3'
  | 'postgres'
  | (string & Record<never, never>);

export interface DataSource {
  id: string;
  workspace_id: string;
  name: string;
  kind: DataSourceKind;
  description: string | null;
  config: Record<string, unknown>;
  created_at: string;
  created_by: string;
  /** The source works but cannot see everything (e.g. Shopify: only the last 60 days of
   *  orders), from the last test or refresh of its connection. */
  warnings?: { code: string; message: string }[];
}

// ───────────────────────────────────────────────────────────────── runs form

export type RunPlan = 'setup' | 'create' | 'compare' | 'search';

/** Payload for POST /experiments/:id/runs. */
export interface RunCreate {
  plan: RunPlan;
  model_id?: string | null;
  plan_params?: Record<string, unknown>;
  sklearn_dataset?: string | null;
  data_inline?: Record<string, unknown>[] | null;
  data_source_id?: string | null;
  target?: string | null;
  compute_agent_id?: string | null;
}

// ─────────────────────────────────────────────────────────── pipelines + deployments

export interface Pipeline {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  tags: string[];
  model_id: string | null;
  origin_run_id: string | null;
  stored_path: string;
  sha256: string | null;
  params: Record<string, unknown>;
  family_id: string | null;
  version: number;
  created_at: string;
  created_by: string;
  // Session-56 UI merge: every new promote creates BOTH a Pipeline and a
  // RegisteredModelVersion. The BE serializer back-fills these so the FE
  // can deep-link straight to /workspaces/:wsId/models/:registered_model_id
  // without an extra round-trip. Pre-session-56 Pipelines return null.
  registered_model_id: string | null;
  registered_model_version_id: string | null;
}

/** Which model answers behind a route (ids and display names only). */
export interface ModelIdentity {
  name: string | null;
  version: number | null;
  algorithm: { id: string; name: string } | null;
  recipe: { mode: 'base' | 'auto' | 'custom' | string; variant_id: string | null; name: string };
  trial_id: string | null;
  run_id: string | null;
  /** On a prediction answer: which kind of model answered. */
  role?: 'champion' | 'challenger' | null;
  challenger_id?: string | null;
}

/** Name and slug a promote or deploy dialog proposes (already free of clashes). */
export interface DeploySuggestion {
  endpoint_slug?: string;
  name?: string;
  model: ModelIdentity | null;
}

export interface Deployment {
  model?: ModelIdentity | null;
  id: string;
  workspace_id: string;
  // pipeline_id is the legacy artifact pointer (still used by the predict
  // path); nullable for registry-only deploys created via the version
  // endpoint. Most flows now also populate the registry IDs below.
  pipeline_id: string | null;
  registered_model_id: string | null;
  registered_model_version_id: string | null;
  trial_id: string | null;
  run_id: string | null;
  endpoint_slug: string;
  status: 'active' | 'paused' | 'archived' | 'pending_approval' | 'rejected';
  auth_mode: 'workspace' | 'api-key' | 'public';
  inference_count: number;
  last_inference_at: string | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  error_count: number;
  created_at: string;
  created_by: string;
  /** Set when predictions add a yes/no `decision` at this threshold (opt-in). */
  decision_rule?: DecisionRule | null;
  /** Control group (percent) the batch panel and schedule wizard start with: 10 for retention cases. */
  default_control_pct?: number;
  /** Emergency override of independent validation still flagging this endpoint. */
  validation_override?: ValidationOverride | null;
}

/** `GET /deployments/{id}/endpoint`: everything to call a deployment from outside the app. */
export interface DeploymentEndpoint {
  model?: ModelIdentity | null;
  deployment_id: string;
  endpoint_slug: string;
  status: string;
  /** Absolute predict URL, built from the API's public base URL setting. */
  url: string;
  method: 'POST';
  auth_mode: 'workspace' | 'api-key' | 'public';
  auth_header: string | null;
  required_scope: string | null;
  /** Browsers on any origin may call it (public and api-key modes). */
  cors: boolean;
  openapi_url: string;
  docs_url: string;
  columns: { name: string; dtype: string }[];
  target: string | null;
  example_request: { rows: Record<string, unknown>[] } | { images: { name: string; base64: string }[] };
  /** `image`: a photo classifier (send files to `url`); absent or `rows` for tables. */
  input_kind?: 'rows' | 'image' | 'text';
  /** Photo classifiers: the labels it can answer with. */
  classes?: string[];
  image_limits?: { max_images: number; max_image_mb: number; formats?: string[] };
  /** Text classifiers: the field of each row that holds the text, and the limits. */
  text_column?: string;
  text_limits?: { max_rows: number; max_chars: number; languages?: string[] };
}

/** Everything to call a deployment from Google Sheets or Excel. */
export interface SheetsKit {
  deployment_id: string;
  endpoint_slug: string;
  endpoint_url: string;
  base_url: string;
  auth_mode: 'workspace' | 'api-key' | 'public';
  needs_key: boolean;
  /** The model's input columns, in training order. */
  columns: string[];
  /** Apps Script (Code.gs) prefilled with the slug, address and columns. */
  apps_script: string;
  excel_manifest_url: string;
  formulas: {
    sheets: string;
    sheets_prob: string;
    excel: string;
    excel_prob: string;
    /** Yes/no of the action rule; absent on older servers. */
    sheets_decision?: string;
    excel_decision?: string;
  };
  limits: { rows_per_call: number; rows_per_request: number; seconds: number };
}

// ──────────────────────────────────────────────────────────── batch predictions

export type BatchJobStatus = 'queued' | 'running' | 'succeeded' | 'failed';

/** Set by the server when the uploaded file does not match the model's columns. */
export interface BatchJobErrorDetails {
  missing_columns?: string[];
  extra_columns?: string[];
  expected_columns?: string[];
  /** Error code (`errors:codes.<code>`) when the rows had values the model cannot use. */
  code?: string;
  params?: Record<string, string>;
}

/** One file-based batch prediction (`/batch-jobs/{id}`). */
export interface BatchJob {
  id: string;
  workspace_id: string;
  deployment_id: string;
  job_id: string | null;
  status: BatchJobStatus;
  input_format: 'csv' | 'excel' | 'parquet';
  input_filename: string | null;
  input_bytes: number | null;
  output_filename: string | null;
  n_rows: number | null;
  options: { ignore_extra_columns?: boolean };
  error: string | null;
  error_details: BatchJobErrorDetails | null;
  warnings: string[];
  /** Extra columns the model does not use, dropped from the prediction (absent on older APIs). */
  ignored_columns?: string[];
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  created_by: string | null;
  /** Relative API path of the result file; set once the job succeeded. */
  download_url: string | null;
}

// ──────────────────────────────────────────────────────────── WebSocket payload

/** Event as delivered over the WebSocket (matches engine Event.to_dict()). */
export interface WsEvent {
  kind: string;
  message: string;
  payload: Record<string, unknown>;
  duration_ms: number | null;
  timestamp: number;
  experiment_id: string | null;
}

// ──────────────────────────────────────────────────────────── LLM advisory

export type LLMProviderName =
  | 'anthropic'
  | 'openai'
  | 'google'
  | 'azure_openai'
  | 'ollama'
  | 'custom_openai_compatible';

/** Canonical output envelope from every consultation. */
export interface LLMAdvice {
  suggested_config_json: Record<string, unknown>;
  suggested_action: string;
  reasoning_summary: string;
  risk_flags: string[];
  /** Language-independent verdict code (deployment review / drift analysis), else null. */
  verdict?: string | null;
}

export interface LLMProviderSettingRead {
  id: string;
  workspace_id: string;
  provider: LLMProviderName;
  base_url: string | null;
  model_name: string;
  enabled: boolean;
  config: Record<string, unknown> | null;
  /** Set server-side; we never ship the plaintext key back to the browser. */
  has_api_key: boolean;
  created_at: string;
  created_by: string;
}

export interface LLMProviderSettingWrite {
  provider: LLMProviderName;
  api_key?: string | null;
  base_url?: string | null;
  model_name: string;
  enabled?: boolean;
  config?: Record<string, unknown> | null;
}

export interface LLMConsultationRead {
  id: string;
  workspace_id: string;
  project_id: string | null;
  experiment_id: string | null;
  run_id: string | null;
  type: string;
  provider: string;
  model_name: string;
  prompt: string;
  response_json: LLMAdvice;
  generated_config_json: Record<string, unknown> | null;
  latency_ms: number | null;
  error: string | null;
  created_at: string;
  created_by: string;
}

export interface TestConnectionResponse {
  ok: boolean;
  provider: string;
  model_name: string;
  error: string | null;
  latency_ms: number | null;
}

// ──────────────────────────────────────────────────────────── API keys

export interface ApiKeyRead {
  id: string;
  name: string;
  prefix: string;
  workspace_id: string | null;
  scopes: string[] | null;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

/** Only present on the POST /auth/api-keys response. Never stored. */
export interface ApiKeyCreateResponse extends ApiKeyRead {
  token: string;
}

export interface ApiKeyCreateRequest {
  name: string;
  workspace_id?: string | null;
  expires_in_days?: number | null;
  scopes?: string[] | null;
}

// ──────────────────────────────────────────────────────────── workspace members

export type WorkspaceRole =
  | 'owner'
  | 'admin'
  | 'project_admin'
  | 'ml_engineer'
  | 'data_scientist'
  | 'analyst'
  | 'annotator'
  | 'viewer'
  | 'service_account'
  | 'annotator'
  | 'member';

/** Admin-class roles — match the backend's `ADMIN_ROLES` set. */
export const ADMIN_WORKSPACE_ROLES: ReadonlySet<WorkspaceRole> = new Set([
  'owner',
  'admin',
  'project_admin',
]);

export interface MemberRead {
  user_id: string;
  email: string;
  display_name: string | null;
  role: WorkspaceRole;
  /** Custom role narrowing `role` (which is then its base role). */
  custom_role_id?: string | null;
  custom_role_name?: string | null;
  is_active: boolean;
  created_at: string;
}

export interface InviteRequest {
  email: string;
  role?: WorkspaceRole;
  /** A workspace custom role; the server sets `role` to its base role. */
  custom_role_id?: string;
}

export interface PatchRoleRequest {
  role?: WorkspaceRole;
  /** Give a custom role of the workspace instead; `role` becomes its base role. */
  custom_role_id?: string | null;
}

// ──────────────────────────────────────────────────────────── drift reports

export type DriftStatus = 'none' | 'mild' | 'moderate' | 'severe';

export type DriftKind =
  | 'psi'
  | 'ks'
  | 'chi2'
  | 'missing_rate'
  | 'insufficient_data'
  /** No category holds 5% of the reference: a frequency PSI cannot see it. */
  | 'not_monitored';

export interface FeatureDriftEntry {
  score: number;
  kind: DriftKind;
  /** Uncapped PSI; null when the feature was not scored (too few samples, or not monitored). */
  psi?: number | null;
  /** Why a `not_monitored` feature is not scored. */
  reason?: string;
  n_reference?: number;
  n_current?: number;
}

export interface PredictionDrift {
  kind: 'js' | 'ks';
  score: number;
  baseline_mean?: number;
  current_mean?: number;
}

export interface DriftReportRead {
  id: string;
  deployment_id: string;
  baseline_artifact_id: string | null;
  window_start: string;
  window_end: string;
  drift_score: number;
  drift_status: DriftStatus;
  feature_drift_json: Record<string, FeatureDriftEntry>;
  prediction_drift_json: PredictionDrift | null;
  sample_size: number | null;
  created_at: string;
  created_by: string;
}

export interface DriftReportCreate {
  window_start: string;
  window_end: string;
  drift_score: number;
  feature_drift_json: Record<string, FeatureDriftEntry>;
  prediction_drift_json?: PredictionDrift | null;
  sample_size?: number | null;
  baseline_artifact_id?: string | null;
}

// ───────────────────────────────────── drift alerts + guarded retraining

export interface DriftSettings {
  deployment_id: string;
  deployment_label: string;
  external: boolean;
  schedule_id: string | null;
  enabled: boolean;
  interval_seconds: number | null;
  cron: string | null;
  psi_threshold: number;
  default_psi_threshold: number;
  feature_thresholds: Record<string, number>;
  /** Values each side needs before a feature is scored. */
  min_samples: number;
  /** Prediction logs after go-live that form the pinned reference window. */
  reference_rows: number;
  /** Most recent prediction logs that form the current window. */
  window_rows: number;
  resolve_ratio: number;
  resolve_after: number;
  live_since: string | null;
  /** Logs needed since go-live before one-row traffic is scored. */
  min_rows: number;
  /** Logged predictions since the model went live. */
  logs_since_live: number;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  latest_report_at: string | null;
  features: {
    name: string;
    psi: number | null;
    insufficient: boolean;
    /** No category holds 5% of the reference, so PSI cannot monitor it. */
    not_monitored?: boolean;
  }[];
}

export interface DriftSettingsUpdate {
  enabled: boolean;
  interval_seconds?: number | null;
  cron?: string | null;
  psi_threshold: number;
  feature_thresholds: Record<string, number>;
  min_samples: number;
  reference_rows: number;
  window_rows: number;
  resolve_ratio: number;
  resolve_after: number;
}

export type DriftAlertStatus = 'open' | 'acknowledged' | 'resolved';

export interface DriftAlert {
  id: string;
  workspace_id: string;
  deployment_id: string;
  deployment_label: string | null;
  drift_report_id: string | null;
  status: DriftAlertStatus;
  psi_threshold: number;
  breached_features: { feature: string; psi: number; threshold: number }[];
  max_psi: number;
  occurrences: number;
  first_seen_at: string | null;
  last_seen_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  resolved_at: string | null;
  notifications: Record<string, string>;
  created_at: string | null;
}

export interface DriftAlertList {
  items: DriftAlert[];
  total: number;
}

export interface DriftCheckResult {
  report: DriftReportRead | null;
  alert: DriftAlert | null;
  message: string | null;
  /** Stable code for `message` (`monitoring:alerts.reasons.*`). */
  message_code?: string | null;
  message_params?: Record<string, string | number> | null;
}

export interface PipelineRef {
  id: string;
  name: string;
  version: number;
}

export interface RetrainSettings {
  deployment_id: string;
  schedule_id: string | null;
  enabled: boolean;
  interval_seconds: number | null;
  cron: string | null;
  pipeline_spec_id: string | null;
  primary_metric: string | null;
  effective_primary_metric: string | null;
  higher_is_better: boolean | null;
  margin: number;
  margin_type: 'absolute' | 'relative';
  timeout_hours: number;
  /** Leave customers you acted on out of the retraining data (default true). */
  exclude_acted?: boolean;
  current_pipeline: PipelineRef | null;
  resolved_pipeline_spec: PipelineRef | null;
  resolved_dataset: { id: string; name: string | null; version: number } | null;
  current_metrics: Record<string, number>;
  problems: string[];
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
}

export interface RetrainSettingsUpdate {
  enabled: boolean;
  interval_seconds?: number | null;
  cron?: string | null;
  pipeline_spec_id?: string | null;
  primary_metric?: string | null;
  /** Left out: the server default (1% of the current score). 0 means any improvement. */
  margin?: number;
  margin_type?: 'absolute' | 'relative';
  timeout_hours: number;
  exclude_acted?: boolean;
}

export type RetrainDecisionStatus =
  | 'pending'
  | 'deciding'
  | 'promoted'
  | 'kept'
  | 'failed'
  | 'skipped';

export interface RetrainDecision {
  id: string;
  deployment_id: string;
  schedule_id: string | null;
  run_id: string | null;
  status: RetrainDecisionStatus;
  primary_metric: string | null;
  higher_is_better: boolean | null;
  margin: number;
  margin_type: 'absolute' | 'relative';
  current_value: number | null;
  candidate_value: number | null;
  candidate_trial_id: string | null;
  candidate_model_id: string | null;
  previous_pipeline: PipelineRef | null;
  new_pipeline: PipelineRef | null;
  pipeline_spec_id: string | null;
  pipeline_spec_version: number | null;
  dataset_id: string | null;
  dataset_version: number | null;
  reason: string | null;
  /** Stable code for `reason` (`monitoring:retrain.reasons.*`). */
  reason_code?: string | null;
  reason_params?: Record<string, string> | null;
  /** What else the retrain did: rows left out because you acted on them, the action rule after a promotion. */
  action_notes?: {
    excluded_acted_rows?: number;
    excluded_acted_rows_skipped?: number;
    decision_rule?: DecisionRule;
  } | null;
  created_at: string | null;
  decided_at: string | null;
}

export interface RetrainDecisionList {
  items: RetrainDecision[];
  total: number;
}

// ──────────────────────────────────────────────────────────── audit logs

export interface AuditLogRead {
  id: string;
  workspace_id: string | null;
  user_id: string | null;
  /** Actor's email, resolved server-side; null when the user is gone or the call was anonymous. */
  user_email?: string | null;
  action: string;
  method: string;
  path: string;
  target_type: string | null;
  target_id: string | null;
  status_code: number | null;
  payload: Record<string, unknown> | null;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
}

export interface AuditLogFilters {
  action?: string;
  user_id?: string;
  workspace_id?: string;
  target_type?: string;
  target_id?: string;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
}

// ──────────────────────────────────────────────────────────── plots

/** A Plotly figure as JSON — pass directly to `<Plot data={fig.data} layout={fig.layout} />`. */
export interface PlotlyFigure {
  data: Array<Record<string, unknown>>;
  layout: Record<string, unknown>;
  frames?: Array<Record<string, unknown>>;
  config?: Record<string, unknown>;
}

export interface PlotEnvelope {
  kind: string;
  task: string;
  figure: PlotlyFigure;
  generated_at: string;
  /** Anomaly plots: rows actually scored (a fixed-seed sample when capped). */
  rows_scored?: number;
  /** Anomaly plots: rows in the run's dataset. */
  rows_total?: number;
}

// ──────────────────────────────────────────────────── Pipeline Studio

/** Render hint for a `StepCard.param_schema` entry — mirrors the engine's
 *  `pycaret.api.cards.ParameterKind`. Kept separate from `ParamKind`
 *  (setup-params) since the vocabularies differ (step params add
 *  `list`, `columns`, `model_id`, `metric_id`, `unknown`). */
export type StepParamKind =
  | 'bool'
  | 'int'
  | 'float'
  | 'string'
  | 'enum'
  | 'list'
  | 'column'
  | 'columns'
  | 'model_id'
  | 'metric_id'
  | 'unknown';

/** One parameter a step's `build()` accepts. Matches the engine's
 *  `ParameterCard.to_dict()`. */
export interface StepParameterCard {
  name: string;
  kind: StepParamKind;
  default: unknown;
  description: string;
  choices: string[] | null;
  minimum: number | null;
  maximum: number | null;
  required: boolean;
  group: string;
}

/** Column-kind vocabulary shared by `StepCard.applicable_dtypes` and
 *  `PipelineSpecValidateRequest.available_columns`. `'any'` only ever
 *  appears on the step side (a real dataset column is never "any"). */
export type StepColumnDtype =
  | 'numeric'
  | 'categorical'
  | 'datetime'
  | 'text'
  | 'boolean'
  | 'any';

/** One registered Pipeline Studio transform-step type, as returned by
 *  `GET /pipeline-steps/catalog`. Matches the engine's `StepCard.to_dict()`. */
export interface StepCard {
  id: string;
  name: string;
  category: string;
  description: string;
  applicable_dtypes: StepColumnDtype[];
  /** Kinds the step can actually run on (a superset of `applicable_dtypes`);
   *  anything else is refused by the API. Absent on older servers. */
  accepted_dtypes?: StepColumnDtype[];
  param_schema: StepParameterCard[];
  changes_columns: boolean;
  /** Optional `pycaret[<extra>]` the step needs (e.g. `'text'`), or null. */
  requires_extra?: string | null;
  /** False when `requires_extra` is not installed on the server; such a
   *  step fails validation. Absent on older servers: treat as available. */
  available?: boolean;
  /** Where the step may run in a forecasting pipeline; empty = not for time series. */
  time_series_scopes?: TimeSeriesStepScope[];
}

export type TimeSeriesStepScope = 'exogenous' | 'target';

export type FoldStrategy = 'expanding' | 'sliding';

/** `model_selection.forecast` of a time-series pipeline. */
export interface ForecastSettings {
  /** Forecast horizon: how many future periods each forecast covers. */
  fh?: number;
  /** Number of cross-validation folds. */
  fold?: number;
  fold_strategy?: FoldStrategy;
  /** Column that orders the series (becomes its time index); detected when omitted. */
  date_column?: string;
  /** How rows that share a date become one (refused when omitted). */
  duplicates?: 'mean' | 'sum' | 'last';
  /** Leave out rows without a readable date (refused when omitted). */
  bad_dates?: 'drop';
  /** Leave out rows whose value is text in a column of numbers. */
  drop_text_target?: boolean;
  /** What a missing date / empty value means: nothing sold (`zero`) or an
   *  unknown reading (`interpolate`). Omitted: from the target's name. */
  gap_fill?: GapFill;
  /** Holiday, bridge-day and retail-event columns from a country's calendar. */
  calendar?: ForecastCalendar;
  /** Column naming the series (SKU, store) when the data holds many series. */
  series_column?: string;
}

export type GapFill = 'zero' | 'interpolate';

/** Countries with a holiday calendar (mirrors `pycaret.utils.calendars.COUNTRIES`). */
export type CalendarCountry = 'AR' | 'CL' | 'CO' | 'CR' | 'ES' | 'MX' | 'PE' | 'US';

export interface ForecastCalendar {
  country: CalendarCountry;
  /** Also mark retail events (Black Friday, Cyber Monday, Hot Sale, Buen Fin). */
  events?: boolean;
}

/** One series of a many-series forecasting trial (`params._series.rows`). */
export interface SeriesResultRow {
  series: string;
  points: number;
  total: number;
  zero_share: number;
  metrics: Record<string, number | null>;
}

/** Per-series results of a forecasting trial over many series (`params._series`). */
export interface SeriesResults {
  column: string;
  total: number;
  trained: number;
  cap: number | null;
  capped: number;
  too_short: number;
  failed: { series: string; error: string }[];
  intermittent: number;
  rows: SeriesResultRow[];
}

/** Cross-validation splitters of a classification / regression pipeline. The
 *  group ones keep every group (see `fold_groups`) inside a single fold. */
export type CvFoldStrategy =
  | 'stratifiedkfold'
  | 'kfold'
  | 'groupkfold'
  | 'stratifiedgroupkfold'
  | 'time_holdout';

/** `model_selection.validation` of a classification / regression pipeline. */
export interface ValidationSettings {
  /** Number of cross-validation folds (engine default 10). */
  fold?: number;
  fold_strategy?: CvFoldStrategy;
  /** Column naming each row's group (a patient, a store); not used as a feature. */
  fold_groups?: string;
  /** `time_holdout`: the date column; the most recent rows are the test. */
  time_column?: string;
  /** Classification: leave out classes with a single row. */
  drop_rare_classes?: boolean;
  /** Regression: leave out rows whose target is text in a column of numbers. */
  drop_text_target?: boolean;
}

/** One step instance inside a `PipelineSpec.steps` array. `id` here is a
 *  per-instance identifier (assigned client-side when the block is
 *  added), distinct from `type` (the `StepCard.id` this instance is of). */
export interface PipelineSpecStep {
  id: string;
  type: string;
  columns: string[];
  params: Record<string, unknown>;
  enabled: boolean;
}

export type TuningMethod = 'none' | 'random' | 'grid' | 'optuna' | 'hpo';

/** Per-algorithm tuning, run after training. `n_iter` applies to random search
 *  only; `n_trials` (trial budget) and `timeout` (seconds) to `optuna` only. */
export interface TuningConfig {
  method: TuningMethod;
  n_iter?: number;
  folds?: number;
  n_trials?: number;
  timeout?: number;
  /** `hpo` only: search method and early stopping (names from the optimization options). */
  sampler?: string;
  pruner?: string | null;
  /** `hpo` only: the edited search space (replaces the model's default ranges). */
  space?: HpoParam[];
  /** Refuse an oversize grid instead of letting the server switch to random search. */
  strict_grid?: boolean;
  /** Written by the server when it replaced an oversize grid with random search. */
  fallback?: { from: 'grid'; reason: string; combinations: number | null; limit: number; n_iter: number };
}

/** Which transformations a model trains with: the base steps, an automatic
 *  adaptation of them to the algorithm, or a named variant of the steps. */
export interface RecipeChoice {
  mode: 'base' | 'auto' | 'custom';
  /** `custom` only. */
  variant_id?: string;
}

/** A named copy of the pipeline's steps (`recipe_variants`, max 12). */
export interface RecipeVariant {
  id: string;
  name: string;
  steps: PipelineSpecStep[];
}

export interface ModelSelectionEntry {
  id: string;
  /** Omitted = base steps (how every older pipeline trains). */
  recipe?: RecipeChoice;
  mode: 'auto' | 'manual';
  /** Estimator kwargs; only sent for `manual` entries. */
  params: Record<string, unknown>;
  /** Omitted (or `method: 'none'`) means no tuning. */
  tuning?: TuningConfig;
}

/** `PipelineSpec.model_selection`. `mode: 'single'` uses `model_id`;
 *  `mode: 'compare'` uses `include` (+ optional `n_select`/`sort`). Kept
 *  as an open record so engine-side additions don't require a frontend
 *  type change (same "don't hardcode the contract" principle as
 *  `SetupParam`). */
export type AutomlMode = 'quick' | 'autopilot' | 'comprehensive' | 'manual';

/** `model_selection.automl`: how deep the algorithm search goes and its budgets. */
export interface AutomlSettings {
  mode: AutomlMode;
  /** Whole minutes from the run's start, 1 to 1440. */
  max_minutes?: number | null;
  /** Algorithms kept, 1 to 100. */
  max_models?: number | null;
  early_stopping?: { patience: number; min_delta: number } | null;
}

export type ImbalanceMethod = 'none' | 'class_weight' | 'oversample' | 'smote' | 'undersample';

/** `model_selection.imbalance` (classification only). */
export interface ImbalanceSettings {
  method: ImbalanceMethod;
  /** Target share of the minority class for the resampling methods. */
  ratio?: number | null;
}

export interface ModelSelection {
  mode: 'single' | 'compare';
  /** AutoML mode and budgets; omitted = Manual (the algorithms listed below). */
  automl?: AutomlSettings;
  imbalance?: ImbalanceSettings;
  /** When non-empty, authoritative: runs as a compare over these ids. */
  models?: ModelSelectionEntry[];
  model_id?: string | null;
  include?: string[];
  n_select?: number;
  sort?: string | null;
  /** Time series only: horizon and cross-validation settings. */
  forecast?: ForecastSettings;
  /** Classification / regression only: folds, fold strategy and group column. */
  validation?: ValidationSettings;
  /** Named variants of the steps that models may use instead of the base. */
  recipe_variants?: RecipeVariant[];
  /** Classification only: LLM candidates scored on the same holdout as the classic models. */
  llm?: LlmSelection;
  [key: string]: unknown;
}

/** One LLM candidate: a workspace endpoint alias plus how it is prompted. */
export interface LlmCandidateSpec {
  alias: string;
  mode: 'zero_shot' | 'few_shot';
  /** Examples in the prompt (few-shot only, 1 to 20). */
  k?: number;
}

export interface LlmSelection {
  text_column?: string | null;
  /** Holdout rows every model is scored on (default 200, at most 1000). */
  max_rows?: number;
  candidates: LlmCandidateSpec[];
}

/** Payload for `POST /projects/:id/pipeline-specs`. */
export interface PipelineSpecCreate {
  name: string;
  task: TaskType;
  target_column?: string | null;
  dataset_id?: string | null;
  steps?: PipelineSpecStep[];
  model_selection?: ModelSelection;
}

/** Payload for `PATCH /pipeline-specs/:id` — editing always creates the
 *  next version in the family; never mutates the row being patched. */
export interface PipelineSpecUpdate {
  name?: string | null;
  /** Refuse with `pipeline_changed_elsewhere` when this version is no longer the newest. */
  expect_latest?: boolean;
  steps?: PipelineSpecStep[] | null;
  model_selection?: ModelSelection | null;
  /** Replaces the saved variants (`[]` removes them); omitted keeps them. */
  recipe_variants?: RecipeVariant[] | null;
  /** Short message for the new version ("what I changed"). */
  label?: string | null;
}

/** `GET/POST /pipeline-specs/...` response shape. Note: task/target live
 *  on the backing `Experiment` (`experiment_id`), not here — the editor
 *  fetches that separately.
 *
 *  `dataset_id` identifies the `Dataset` snapshot; `data_source_id` is the
 *  `DataSource` that snapshot was cut from, resolved server-side. It is
 *  `null` when the spec has no dataset or the `Dataset` row is gone. */
export interface PipelineSpecRead {
  id: string;
  experiment_id: string;
  dataset_id: string | null;
  data_source_id: string | null;
  name: string;
  family_id: string;
  version: number;
  steps: PipelineSpecStep[];
  model_selection: ModelSelection;
  created_at: string;
  created_by: string;
  /** Optional message of this version, like a commit message. */
  label?: string | null;
  /** Version of the same pipeline this one was restored from. */
  restored_from_version?: number | null;
  /** The pipeline version this one was duplicated from. */
  forked_from?: PipelineSpecForkOrigin | null;
}

export interface PipelineSpecForkOrigin {
  spec_id: string;
  version: number;
  name: string;
  deleted: boolean;
}

/** Payload for `POST /pipeline-specs/:id/clone`. */
export interface PipelineSpecCloneRequest {
  name?: string | null;
  dataset_id?: string | null;
  target_column?: string | null;
}

/** `GET/POST /workspaces/:id/pipeline-templates` row: steps + model
 *  selection with no dataset. Not an `ExperimentTemplate`. */
export interface PipelineTemplate {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  task: TaskType;
  steps: PipelineSpecStep[];
  model_selection: ModelSelection;
  created_at: string;
  created_by: string;
}

/** Payload for `POST /pipeline-templates/:id/create-pipeline`. */
export interface PipelineFromTemplateRequest {
  project_id: string;
  name: string;
  dataset_id?: string | null;
  target_column?: string | null;
  task?: TaskType | null;
}

export interface PipelineSpecValidationError {
  step_id: string;
  message: string;
  /** Server error code + params, when known: use them to localize `message`. */
  code?: string | null;
  params?: Record<string, unknown> | null;
}

export interface PipelineSpecValidateResponse {
  valid: boolean;
  errors: PipelineSpecValidationError[];
  remaining_columns: string[];
}

/** Body for `POST /pipeline-specs/:id/preview-step`: the editor's unsaved
 *  steps (candidate included) and which one to preview. Nothing is saved. */
export interface PipelineStepPreviewRequest {
  steps: PipelineSpecStep[];
  step_id: string;
  available_columns?: Record<string, string>;
  rows?: number;
}

export interface PipelineStepPreviewSample {
  columns: string[];
  rows: unknown[][];
}

/** `ok`: sample computed; `invalid`: the server would reject the step (see
 *  `error`); `unavailable`: no readable data to preview on. */
export interface PipelineStepPreviewResponse {
  status: 'ok' | 'invalid' | 'unavailable';
  error: PipelineSpecValidationError | null;
  message: string | null;
  input_columns: string[];
  output_columns: string[];
  added_columns: string[];
  removed_columns: string[];
  before: PipelineStepPreviewSample;
  after: PipelineStepPreviewSample;
  sample_rows: number;
}

/** Payload for `POST /pipeline-specs/:id/execute` — same data-source
 *  shape as `RunCreate`; exactly one of the three should be set. */
export interface PipelineSpecExecuteRequest {
  sklearn_dataset?: string | null;
  data_inline?: Record<string, unknown>[] | null;
  data_source_id?: string | null;
}

// ──────────────────────────────────── deterministic recommendations (§6)

/** One item of `GET /data-sources/:id/recommendations`.
 *
 *  Mirrors an element of the engine's
 *  `pycaret.steps.recommender.recommend_steps()` output exactly: a
 *  ready-to-paste `PipelineSpecStep`, the id of the rule that produced it,
 *  and `reasoning` — a human-readable sentence interpolating the *actual*
 *  column names and statistics that triggered the rule
 *  ("`income` (184 outliers, 12.3% de las filas) — muchos outliers …").
 *
 *  `reasoning` is the whole point of the feature for a user whose scarce
 *  resource is ML judgement: render it **verbatim**, never paraphrased,
 *  summarised or truncated. */
export interface StepRecommendation {
  step: PipelineSpecStep;
  rule: string;
  reasoning: string;
  /** Stable code (== `rule`) + params to localise `reasoning`; absent on older servers. */
  reason_code?: string;
  reason_params?: Record<string, unknown>;
}

/** `GET /data-sources/:id/recommendations` response — matches the server's
 *  `RecommendationResponse` (`api/schemas.py`).
 *
 *  `target_column` echoes back the label the rules actually held out —
 *  either the caller's `target_column` query param or the one the server
 *  resolved from the Experiments bound to this DataSource — so the UI can
 *  state which column was excluded instead of silently guessing.
 *
 *  An empty `recommendations` list is a real, meaningful answer: the
 *  deterministic rules found nothing to flag. It is not an error state. */
export interface RecommendationResponse {
  data_source_id: string;
  target_column: string | null;
  recommendations: StepRecommendation[];
}

/** `GET|POST|DELETE /pipeline-specs/:id/recommendation-dismissals` — the
 *  caller's own dismissed recommendation rules, persisted server-side per
 *  user, spec family (so they survive new versions) and the family's data
 *  source. `data_source_id` is `null` (and `rules` empty) when the spec has
 *  no dataset. Matches `RecommendationDismissalsResponse` (`api/schemas.py`). */
export interface RecommendationDismissals {
  spec_family_id: string;
  data_source_id: string | null;
  rules: string[];
}

export interface PlotKindDetail {
  requires: string[];
  binary_only?: boolean;
}

export interface PlotRegistry {
  tasks: Record<string, string[]>;
  details: Record<string, Record<string, PlotKindDetail>>;
}

/**
 * Recursive serialization of a fitted sklearn Pipeline. The shape is
 * driven by what the trial-detail endpoint returns; the React diagram
 * mirrors the discriminated union directly.
 */
export type PipelineNodeType =
  | 'pipeline'
  | 'column_transformer'
  | 'feature_union'
  | 'leaf'
  | 'passthrough';

export interface PipelineNodeBase {
  name: string;
  class: string;
  module: string;
  params: Record<string, unknown>;
  is_estimator?: boolean;
  is_root?: boolean;
}

export interface PipelineLeafNode extends PipelineNodeBase {
  type: 'leaf' | 'passthrough';
}

export interface PipelineCompositeNode extends PipelineNodeBase {
  type: 'pipeline';
  children: PipelineNode[];
}

export interface PipelineColumnTransformerBranch {
  name: string;
  /** True for the ColumnTransformer's "everything else" slot. */
  remainder?: boolean;
  columns: (string | number | boolean)[];
  transformer: PipelineNode;
}

export interface PipelineColumnTransformerNode extends PipelineNodeBase {
  type: 'column_transformer';
  branches: PipelineColumnTransformerBranch[];
}

export interface PipelineFeatureUnionBranch {
  name: string;
  transformer: PipelineNode;
}

export interface PipelineFeatureUnionNode extends PipelineNodeBase {
  type: 'feature_union';
  branches: PipelineFeatureUnionBranch[];
}

export type PipelineNode =
  | PipelineLeafNode
  | PipelineCompositeNode
  | PipelineColumnTransformerNode
  | PipelineFeatureUnionNode;

/** Externally hosted model registered for monitoring (no key). */
export interface ExternalDeployment {
  id: string;
  workspace_id: string;
  deployment_id: string;
  trial_id: string;
  name: string;
  platform: string;
  url: string | null;
  key_prefix: string | null;
  key_active: boolean;
  key_rotated_at: string | null;
  last_ingest_at: string | null;
  record_count: number;
  created_at: string | null;
  monitor_url: string;
  /** Set when registered from a model reference instead of a trial. */
  model_ref?: ExternalModelRef | null;
  source?: 'trial' | 'reference';
}

/** A model that lives elsewhere, described by hand (no trial needed). */
export interface ExternalModelRef {
  name: string;
  version?: string | null;
  uri?: string | null;
  framework?: string | null;
  task?: string | null;
  target?: string | null;
  columns?: Array<{ name: string; dtype: string }>;
}

/** Create / rotate-key response: the plaintext ingestion key is shown once. */
export interface ExternalDeploymentWithKey extends ExternalDeployment {
  key: string;
}

// ── Evaluation limits & usage ──────────────────────────────────────────

/** `evaluation` is the one hosted account; the others are retired plans an old server may still report. */
export type PlanId = 'self_hosted' | 'evaluation' | 'free' | 'pro' | 'team';

export interface PlanLimits {
  max_report_schedules?: number | null;
  max_report_recipients?: number | null;
  max_report_runs_per_day?: number | null;
  min_report_interval_seconds?: number | null;
  max_saved_pivots?: number | null;
  max_pivot_rows?: number | null;
  max_science_sweep_points?: number | null;
  max_saved_science_reports?: number | null;
  max_science_seconds?: number | null;
  max_pivot_cells?: number | null;
  max_dashboards?: number | null;
  /** Dashboard templates a workspace may keep. */
  max_dashboard_templates?: number | null;
  /** PNG/PDF dashboard exports per workspace per UTC day. */
  max_dashboard_exports_per_day?: number | null;
  max_dataset_bytes: number | null;
  max_datasets: number | null;
  max_concurrent_trials: number | null;
  max_storage_bytes: number | null;
  max_members: number | null;
  /** Always false on the hosted server (no GPU). */
  gpu: boolean;
  /** Abuse limits; absent from older servers. */
  max_runs_per_day?: number | null;
  max_trial_seconds?: number | null;
  /** Series one forecasting run trains (one per product or store). */
  max_forecast_series?: number | null;
  max_deployments?: number | null;
  max_endpoint_predictions_per_month?: number | null;
  max_training_cpu_minutes_per_month?: number | null;
  max_agency_clients?: number | null;
  max_finetune_jobs_per_month?: number | null;
  max_feature_views?: number | null;
  max_online_feature_rows?: number | null;
  max_feature_stream_ingests?: number | null;
  max_feature_transforms?: number | null;
  max_quarantined_rows?: number | null;
  /** Audit-log streams per workspace. */
  max_audit_sinks?: number | null;
  /** External catalog connections per workspace. */
  max_catalog_connections?: number | null;
  /** Model versions copied or imported into a workspace per UTC day. */
  max_model_transfers_per_day?: number | null;
  /** Days an activity event is kept. */
  max_activity_retention_days?: number | null;
  /** Activity events kept per workspace (the oldest are dropped first). */
  max_activity_events?: number | null;
  /** Chat or paging routes (Slack, Teams, PagerDuty) per workspace. */
  max_inbox_routes?: number | null;
  /** Followed items per workspace. */
  max_watches?: number | null;
  /** LLM traces stored per workspace per UTC day. */
  max_traces_per_day?: number | null;
  /** Days a trace is kept before it is deleted. */
  max_trace_retention_days?: number | null;
  /** Model-judged online evaluations per workspace per UTC day. */
  max_online_evals_per_day?: number | null;
  /** Online evaluation rules per workspace. */
  max_online_rules?: number | null;
  /** Training jobs (your own code on your machines) waiting or running at once. */
  max_concurrent_training_jobs?: number | null;
  max_training_gpu_hours_per_month?: number | null;
  max_tracking_runs?: number | null;
  max_tracking_bytes?: number | null;
  max_tracking_imports_per_day?: number | null;
  max_model_upload_bytes?: number | null;
  max_model_uploads_per_day?: number | null;
  max_hpo_trials_per_study?: number | null;
  max_hpo_parallelism?: number | null;
  max_hpo_active_studies?: number | null;
  max_hpo_studies?: number | null;
  max_serving_runtimes?: number | null;
  max_runtime_replicas?: number | null;
  max_stream_consumers?: number | null;
  max_deploy_targets?: number | null;
  max_target_deployments?: number | null;
  max_target_replicas?: number | null;
  max_gpu_pool_gpus?: number | null;
  max_async_pending?: number | null;
  max_load_test_requests?: number | null;
  /** Caps listed since INT21b (pipelines, notebooks, labeling, data validation, explanations, ...). */
  max_log_bytes_per_day?: number | null;
  min_schedule_seconds?: number | null;
  max_compute_agents?: number | null;
  max_compute_clusters?: number | null;
  max_compute_pools?: number | null;
  max_pool_nodes?: number | null;
  max_pool_gpus?: number | null;
  max_manual_links?: number | null;
  max_images?: number | null;
  max_image_zip_bytes?: number | null;
  max_embed_seconds?: number | null;
  max_prediction_schedules?: number | null;
  max_prediction_rows?: number | null;
  max_prediction_runs_per_day?: number | null;
  max_action_rules?: number | null;
  max_action_destinations?: number | null;
  max_challengers?: number | null;
  max_split_percent?: number | null;
  max_record_retention_days?: number | null;
  max_pipelines?: number | null;
  max_pipeline_steps?: number | null;
  max_pipeline_runs_per_day?: number | null;
  max_pipeline_triggers?: number | null;
  max_pipeline_parallel?: number | null;
  max_notebook_servers?: number | null;
  max_notebook_hours_per_month?: number | null;
  max_notebook_runs_per_month?: number | null;
  max_notebook_cpu?: number | null;
  max_notebook_memory_mb?: number | null;
  max_notebook_versions?: number | null;
  max_labeling_items?: number | null;
  max_validation_suites?: number | null;
  max_validation_runs_per_day?: number | null;
  /** w1-de-transforms: SQL models, model runs per day, partitions of one backfill, stored data contracts. */
  max_transform_models?: number | null;
  max_fleet_actions_per_day?: number | null;
  max_fleet_action_targets?: number | null;
  max_runbooks?: number | null;
  max_breach_workflows?: number | null;
  max_autoscale_policies?: number | null;
  max_transform_runs_per_day?: number | null;
  max_backfill_partitions?: number | null;
  max_data_contracts?: number | null;
  max_glossary_terms?: number | null;
  max_catalog_llm_per_day?: number | null;
  max_explained_rows_per_day?: number | null;
  agency?: boolean | null;
  model_approvals?: boolean | null;
  max_reproductions_per_day?: number | null;
  max_cost_budgets?: number | null;
  max_rls_policies?: number | null;
  max_embed_tokens?: number | null;
  max_semantic_models?: number | null;
  max_access_groups?: number | null;
  max_resource_grants?: number | null;
  max_collab_editors?: number | null;
  max_collab_docs?: number | null;
  max_collab_comments?: number | null;
  max_collab_doc_bytes?: number | null;
  max_semantic_join_rows?: number | null;
  max_saved_queries?: number | null;
  max_query_rows?: number | null;
  max_open_requests?: number | null;
  max_materializations?: number | null;
  max_materialize_rows?: number | null;
  max_rag_sources?: number | null;
  max_rag_source_items?: number | null;
  max_gateway_cache_entries?: number | null;
  max_pred_sinks?: number | null;
  max_pred_sink_rows_per_day?: number | null;
  max_pred_sink_retention_days?: number | null;
  max_pred_sink_destinations?: number | null;
  /** Account and run caps listed since INT21c (the sync test keeps them in step with the API). */
  max_projects?: number | null;
  max_dataset_rows?: number | null;
  max_dataset_columns?: number | null;
  max_owned_workspaces?: number | null;
  max_concurrent_runs_per_user?: number | null;
  max_run_seconds?: number | null;
  max_form_predictions_per_month?: number | null;
  /** AutoML: per run, and per workspace per UTC day. */
  max_automl_models?: number | null;
  max_automl_minutes?: number | null;
  max_automl_runs_per_day?: number | null;
  max_automl_minutes_per_day?: number | null;
  /** Rows one scale job reads, and rows one batch scoring at scale reads. */
  max_scale_rows?: number | null;
  max_scale_batch_rows?: number | null;
  /** Cloud connections (buckets, hubs, Databricks) and bytes one import may bring in. */
  max_integration_connections?: number | null;
  max_integration_import_bytes?: number | null;
  /** Every connection of a workspace, and rows one connector import may read. */
  max_connections?: number | null;
  max_connector_import_rows?: number | null;
  /** Agent runtime: agents kept, runs started per UTC day, steps (model decisions) of one run. */
  max_agents?: number | null;
  max_agent_runs_per_day?: number | null;
  max_agent_steps?: number | null;
  /** agents-ship: triggers, publications and long-term memory items per workspace; tasks per evaluation set. */
  max_agent_triggers?: number | null;
  max_agent_publications?: number | null;
  max_agent_memory_items?: number | null;
  max_agent_eval_cases?: number | null;
}

export interface UsageItem {
  key:
    | 'datasets'
    | 'storage'
    | 'concurrent_trials'
    | 'members'
    | 'projects'
    | 'deployments'
    | 'training_minutes'
    | 'endpoint_predictions'
    | 'agency_clients'
    | 'finetune_jobs'
    | 'feature_views'
    | 'online_feature_rows'
    | 'feature_stream_ingests'
    | 'feature_transforms'
    | 'quarantined_rows'
    | 'activity_events'
    | 'inbox_routes'
    | 'watches'
    | 'transform_models'
    | 'transform_runs_today'
    | 'data_contracts'
    | 'glossary_terms'
    | 'catalog_llm_today'
    | 'traces'
    | 'training_jobs'
    | 'training_gpu_hours'
    | 'tracking_runs'
    | 'tracking_storage'
    | 'tracking_imports'
    | 'model_uploads'
    | 'serving_runtimes'
    | 'stream_consumers'
    | 'deploy_targets'
    | 'target_deployments'
    | 'online_evals'
    | 'automl_runs_today'
    | 'automl_minutes_today'
    | 'reproductions'
    | 'cost_budgets'
    | 'integration_connections'
    | 'connections'
    | 'compute_pools'
    | 'pool_nodes'
    | 'manual_links'
    | 'rls_policies'
    | 'embed_tokens'
    | 'semantic_models'
    | 'dashboards'
    | 'dashboard_templates'
    | 'dashboard_exports'
    | 'saved_queries'
    | 'ai_agents'
    | 'agent_runs_today'
    | 'agent_triggers'
    | 'agent_publications'
    | 'agent_memory_items'
    | 'open_requests'
    | 'materializations'
    | 'rag_sources'
    | 'gateway_cache_entries'
    | 'fleet_actions_today'
    | 'runbooks'
    | 'breach_workflows'
    | 'autoscale_policies'
    | 'pred_sinks'
    | 'pred_sink_rows_today'
    | 'access_groups'
    | 'resource_grants'
    | 'collab_docs'
    | 'collab_comments';
  label: string;
  current: number;
  /** `null` means unlimited. */
  max: number | null;
  /** `hours`: a decimal number of hours (GPU hours), shown with one decimal. */
  unit: 'count' | 'bytes' | 'minutes' | 'hours';
  /** `month` / `day` when the counter starts again every UTC month / day. */
  period?: 'month' | 'day' | null;
}

export interface BillingOverview {
  workspace_id: string;
  plan: PlanId;
  plan_label: string;
  /** `null` on the unlimited self-hosted plan. */
  limits: PlanLimits | null;
  usage: UsageItem[];
  artifact_bytes: number;
  dataset_bytes: number;
  /** True while the hosted evaluation limits apply. */
  evaluation?: boolean;
  sales_email?: string;
  /** Where the license is explained. */
  license_url?: string;
  /** The owner's evaluation workspaces share one storage cap. */
  storage_shared?: boolean;
}

export type PlanLimitKey =
  | 'dataset_size'
  | 'datasets'
  | 'storage'
  | 'concurrent_trials'
  | 'members'
  | 'agents'
  | 'gpu';

/** Structured `detail` of an HTTP 402 quota refusal. */
export interface PlanLimitDetail {
  code: 'plan_limit';
  limit: PlanLimitKey;
  current: number | null;
  max: number | null;
  plan: PlanId;
  message: string;
}

/** One row of `GET /projects/{id}/runs`. */
export interface ProjectRunItem {
  id: string;
  experiment_id: string;
  /** Set by the workspace-wide list so rows can show their project. */
  project_id?: string | null;
  project_name?: string | null;
  experiment_name: string | null;
  status: RunStatus;
  pipeline_spec_id: string | null;
  pipeline_name: string | null;
  pipeline_spec_version?: number | null;
  best_model_id: string | null;
  best_model_name: string | null;
  primary_metric: string | null;
  primary_metric_value: number | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  created_at: string;
  /** `"code"` for a run logged from the user's own code. */
  source?: string | null;
  tracking_name?: string | null;
}

export interface ProjectRunList {
  items: ProjectRunItem[];
  total: number;
  limit: number;
  offset: number;
}

// ── Version comparison (`GET /pipeline-specs/:a/diff/:b`) ──────────────────

export interface DiffValueChange {
  key: string;
  kind: 'added' | 'removed' | 'changed';
  from: unknown;
  to: unknown;
}

export interface DiffStep {
  id: string;
  type: string;
  columns: string[];
  params: Record<string, unknown>;
  enabled: boolean;
  index: number;
}

export interface DiffStepChange {
  id: string;
  type: string;
  index: number;
  enabled?: { from: boolean; to: boolean };
  columns?: { added: string[]; removed: string[] };
  params?: DiffValueChange[];
}

export interface DiffSteps {
  added: DiffStep[];
  removed: DiffStep[];
  changed: DiffStepChange[];
  reordered: boolean;
  counts: { added: number; removed: number; changed: number };
}

export interface DiffRecipeChoice {
  mode: 'base' | 'auto' | 'custom';
  variant_id: string | null;
  name: string | null;
}

export interface DiffModelEntry {
  id: string;
  mode: 'auto' | 'manual';
  params: Record<string, unknown>;
  tuning: Record<string, unknown> | null;
  recipe?: DiffRecipeChoice;
}

export interface DiffModelChange {
  id: string;
  mode?: { from: string; to: string };
  params?: DiffValueChange[];
  tuning?: {
    from: Record<string, unknown> | null;
    to: Record<string, unknown> | null;
    changes: DiffValueChange[];
  };
  recipe?: { from: DiffRecipeChoice; to: DiffRecipeChoice };
}

export interface DiffRecipes {
  added: { id: string; name: string; steps: number }[];
  removed: { id: string; name: string; steps: number }[];
  changed: { id: string; name: string; renamed_from?: string; steps: DiffSteps }[];
  counts: { added: number; removed: number; changed: number };
}

export interface DiffDataset {
  id: string;
  data_source_id: string | null;
  name: string | null;
}

export interface PipelineDiff {
  identical: boolean;
  steps: DiffSteps;
  recipes: DiffRecipes;
  models: {
    added: DiffModelEntry[];
    removed: DiffModelEntry[];
    changed: DiffModelChange[];
    counts: { added: number; removed: number; changed: number };
    options: DiffValueChange[];
  };
  validation: DiffValueChange[];
  forecast: DiffValueChange[];
  dataset: { from: DiffDataset | null; to: DiffDataset | null } | null;
  target: { from: string | null; to: string | null } | null;
  name: { from: string; to: string } | null;
  truncated: boolean;
}

export interface DiffScoredRun {
  run_id: string;
  metric: string;
  value: number;
  model: string | null;
  finished_at: string | null;
}

export interface PipelineDiffResults {
  metric: string | null;
  greater_is_better: boolean | null;
  a: DiffScoredRun | null;
  b: DiffScoredRun | null;
  delta: number | null;
  improved: boolean | null;
  runs_a: number;
  runs_b: number;
}

export interface PipelineDiffSide {
  id: string;
  version: number;
  name: string;
  label: string | null;
  restored_from_version: number | null;
  created_at: string;
  created_by: string;
  deleted: boolean;
}

export interface PipelineSpecDiff {
  a: PipelineDiffSide;
  b: PipelineDiffSide;
  task: string | null;
  diff: PipelineDiff;
  results: PipelineDiffResults;
}

/** A working public link (the secret part is never returned again). */
export interface ShareLink {
  id: string;
  created_at: string | null;
  created_by: string | null;
  expires_at: string | null;
  show_column_names: boolean;
  show_dataset_name: boolean;
  show_class_labels: boolean;
  include_all_models: boolean;
  /** `rendering` until the worker has drawn the charts, then `ready` (or `failed`). */
  status: 'rendering' | 'ready' | 'failed';
  charts: number;
  pipeline_name: string | null;
  /** Only on the workspace list. */
  run_id?: string;
}

export interface ShareList {
  sharing_enabled: boolean;
  /** Only on the workspace list. */
  max_active?: number;
  items: ShareLink[];
}

export interface ShareOptions {
  show_column_names: boolean;
  show_dataset_name: boolean;
  show_class_labels: boolean;
  include_all_models: boolean;
}

export interface ShareCreateBody extends ShareOptions {
  /** `null`: never expires. */
  expires_in_days: 7 | 30 | 90 | null;
}

/** The new link; `token` / `path` are shown once. */
export interface ShareCreated extends ShareOptions {
  id: string;
  token: string;
  path: string;
  url: string;
  status: 'rendering';
  expires_at: string | null;
}

/** Exactly what a link made with the chosen options would publish. */
export interface SharePreview {
  pipeline_name: string;
  task: string;
  steps: string[];
  models: string[];
  recipes: string[];
  metrics: string[];
  charts: { kind: string; model: string | null }[];
  dataset: { rows: boolean; columns: boolean; target: boolean; name: string | null };
  column_names: boolean;
  class_labels: boolean;
}


// ───────────────────────────── Tracking: runs logged from the user's own code

export interface TrackingMetricValue {
  value: number;
  step: number;
  timestamp: number;
}

export interface TrackingFileInfo {
  name: string;
  size_bytes: number;
  sha256: string | null;
  content_type: string | null;
  created_at: string;
}

export interface TrackingRun {
  id: string;
  experiment_id: string;
  experiment_name: string | null;
  project_id: string | null;
  workspace_id: string;
  name: string | null;
  status: RunStatus;
  source: 'code';
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  created_by: string;
  created_at: string;
  counts: {
    params: number;
    tags: number;
    metrics: number;
    metric_points: number;
    files: number;
    file_bytes: number;
  };
  params: Record<string, string>;
  tags: Record<string, string>;
  metrics: Record<string, TrackingMetricValue>;
  files: TrackingFileInfo[];
}

export interface TrackingPoint {
  step: number;
  value: number;
  timestamp: number;
}

export interface TrackingCompare {
  runs: { id: string; name: string | null; status: string }[];
  params: { key: string; values: (string | null)[]; differs: boolean }[];
  metrics: { key: string; values: (number | null)[] }[];
  /** metric -> one series per run (same order as `runs`). */
  series: Record<string, TrackingPoint[][]>;
}

// ───────────────────────────── compute agents (bring your own compute)

export type ComputeAgentStatus = 'online' | 'offline' | 'revoked';

export interface ComputeAgentGpu {
  name: string;
  memory_gb: number | null;
}

/** A machine of the workspace that trains for it (`GET /workspaces/{id}/compute-agents`). */
export interface ComputeAgent {
  id: string;
  workspace_id: string;
  name: string;
  status: ComputeAgentStatus;
  token_prefix: string;
  last_seen_at: string | null;
  created_at: string;
  token_rotated_at: string | null;
  revoked_at: string | null;
  version: string | null;
  os: string | null;
  hostname: string | null;
  cpu_count: number | null;
  ram_gb: number | null;
  gpus: ComputeAgentGpu[];
  frameworks: Record<string, boolean>;
  has_gpu: boolean;
  active_jobs: number;
  /** Kinds of work the agent accepts (`trial`, `custom_train`, `pkg_serve`, `pkg_batch`). */
  capabilities: string[];
  /** Address other agents use to reach this one (multi-machine training); null when not set. */
  advertise_addr: string | null;
}

/** Returned once on create and on rotate: the token is never shown again. */
export interface ComputeAgentCreated extends ComputeAgent {
  token: string;
  /** Linux / macOS: writes a private env file with the token, then starts the container. */
  command: string;
  /** The same for Windows PowerShell. */
  command_windows: string;
  /** The env file's lines (URL and token). */
  env_file: string;
}

// ---------------------------------------------------------------- scheduled predictions

export type PredFrequency = 'daily' | 'weekly' | 'monthly' | 'cron';

export interface PredTimetable {
  frequency: PredFrequency;
  hour?: number;
  minute?: number;
  /** 0 = Monday. */
  weekday?: number;
  /** 1 to 28. */
  day?: number;
  cron?: string;
}

export type PredFilterOp = '>' | '>=' | '<' | '<=' | '==' | '!=' | 'contains' | 'is_empty' | 'not_empty';

export interface PredFilter {
  column: string;
  op: PredFilterOp;
  value?: number | string;
}

export interface PredOutput {
  filters?: PredFilter[];
  sort?: { column: string; descending: boolean };
  top_n?: number;
  columns?: string[];
  id_columns?: string[];
  /** Percent (0-50) of the rows the rule acts on, held out on purpose (`control` = 1). */
  control_pct?: number;
}

export interface PredDelivery {
  email?: { enabled: boolean; user_ids: string[] };
  webhook?: { enabled: boolean };
}

export interface PredRunSummary {
  rows_in: number;
  rows_matched: number;
  rows_out: number;
  filtered: boolean;
  previous_matched: number | null;
  change: number | null;
  new_in_list: number | null;
}

export interface PredRun {
  id: string;
  schedule_id: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  trigger: 'schedule' | 'manual';
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  rows_in: number | null;
  rows_matched: number | null;
  rows_out: number | null;
  output_bytes: number | null;
  summary: PredRunSummary | null;
  delivery: {
    email?: { status: string; sent: number; attached?: boolean };
    webhook?: { fired: number };
    failure_email?: boolean;
  } | null;
  warnings: string[];
  error: string | null;
  error_code: string | null;
  error_params: Record<string, unknown>;
  downloadable: boolean;
  download_url: string | null;
  expires_at: string | null;
}

export interface PredSchedule {
  id: string;
  workspace_id: string;
  deployment_id: string;
  deployment_slug: string | null;
  data_source_id: string | null;
  data_source_name: string | null;
  name: string;
  enabled: boolean;
  timetable: PredTimetable;
  timezone: string;
  output: PredOutput;
  delivery: PredDelivery;
  link: { enabled: boolean; created_at: string | null; rotated_at: string | null };
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  consecutive_failures: number;
  last_run: PredRun | null;
  created_at: string | null;
  created_by: string | null;
}

export interface PredScheduleInput {
  name: string;
  data_source_id: string;
  timetable: PredTimetable;
  timezone: string;
  output: PredOutput;
  delivery: PredDelivery;
  enabled?: boolean;
}

export interface PredPreview {
  columns: string[];
  out_columns: string[];
  rows: Record<string, string | number | boolean | null>[];
  rows_in: number;
  rows_matched: number;
  rows_out: number;
  sampled: boolean;
  warnings: string[];
}

export interface PredRecipient {
  id: string;
  name: string | null;
  email: string;
}

export interface PredLink {
  url: string;
  importdata: string;
  rotated: boolean;
}

export type ChallengerMode = 'shadow' | 'split' | 'paused';

export interface Challenger {
  id: string;
  deployment_id: string;
  pipeline_id: string;
  registered_model_version_id: string | null;
  label: string | null;
  mode: ChallengerMode;
  split_percent: number;
  former_champion: boolean;
  dropped_count: number;
  created_at: string;
  model: ModelIdentity | null;
}

export interface ChallengerLimits {
  max_challengers: number | null;
  max_split_percent: number;
  challengers: number;
  split_used: number;
}

export interface ChallengerList {
  champion: ModelIdentity | null;
  items: Challenger[];
  limits: ChallengerLimits;
}

export interface ActualsMetric {
  n: number;
  value: number | null;
}

export interface ChallengerStats extends Challenger {
  requests: number;
  served_requests: number;
  error_rate: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  agreement_rate: number | null;
  agreement_rows: number;
  with_actuals: ActualsMetric;
  champion_same_requests: ActualsMetric;
  /** The challenger on the same requests as `champion_same_requests` (newer servers). */
  challenger_same_requests?: ActualsMetric;
  delta: number | null;
  /** Same requests, more than `verdict_margin` apart, enough outcomes (newer servers). */
  verdict?: ChallengerVerdict;
  enough_actuals: boolean;
}

export type ChallengerVerdict = 'better' | 'worse' | 'no_clear_difference' | 'not_enough_data';

export interface ChallengerComparison {
  days: number;
  metric: 'accuracy' | 'mae';
  higher_is_better: boolean;
  min_actuals: number;
  /** Share of the champion's value a challenger must differ by to be called better / worse. */
  verdict_margin?: number;
  champion: {
    requests: number;
    rows: number;
    error_rate: number | null;
    p50_latency_ms: number | null;
    p95_latency_ms: number | null;
    with_actuals: ActualsMetric;
    model: ModelIdentity | null;
  };
  challengers: ChallengerStats[];
  shadow_queue_dropped: number;
}

/** `POST .../promote`: promoted now, or an approval request was opened. */
export interface ChallengerPromoteResult {
  promoted: boolean;
  approval?: { id: string; status: string; required_approvals?: number; kind?: string; model_approval?: boolean };
}

/** One question of a public prediction form (editor's view). */
export interface PublicFormField {
  key: string;
  column: string;
  kind: 'number' | 'choice' | 'yesno' | 'date' | 'text';
  label: string;
  help: string;
  hidden: boolean;
  /** What a hidden question always sends. */
  default: string | number | boolean | null;
  options?: (string | number | boolean)[];
  integer?: boolean;
}

export interface PublicFormDecision {
  positive_class: string;
  threshold: number;
  yes_text: string;
  no_text: string;
}

/** `GET /deployments/{id}/form`: the form's settings and usage (never its link). */
export interface PublicForm {
  id: string;
  deployment_id: string;
  enabled: boolean;
  title: string;
  description: string;
  has_logo: boolean;
  fields: PublicFormField[];
  decision: PublicFormDecision | null;
  task: string | null;
  classes: string[];
  predictions_total: number;
  predictions_month: number;
  /** `null`: no monthly limit on this plan. */
  month_cap: number | null;
  last_used_at: string | null;
  created_at: string | null;
  token_rotated_at: string | null;
}

export interface PublicFormState {
  form: PublicForm | null;
  sharing_enabled: boolean;
  /** `false` when the server has no public address. */
  available: boolean;
}

/** Create and rotate answer with the link, once. */
export interface PublicFormCreated extends PublicForm {
  token: string;
  path: string;
  url: string;
}

export interface PublicFormPatch {
  title?: string;
  description?: string;
  enabled?: boolean;
  fields?: {
    key: string;
    label?: string;
    help?: string;
    hidden?: boolean;
    default?: string | number | boolean | null;
  }[];
  decision?: PublicFormDecision | null;
}


// ───────────────────────────────────────────────────────────── agency mode

export interface AgencyClient {
  id: string;
  workspace_id: string;
  name: string;
  contact_name: string | null;
  contact_email: string | null;
  brand_color: string | null;
  has_logo: boolean;
  logo_version: string | null;
  created_at: string | null;
  project_count?: number;
}

export interface AgencyProfile {
  name: string | null;
  show_prepared_by: boolean;
  has_logo: boolean;
  logo_version: string | null;
}

export interface AgencyOverview {
  /** False when the workspace plan does not include agency mode. */
  enabled: boolean;
  clients: AgencyClient[];
  agency: AgencyProfile;
  max_clients: number;
}

export interface ClientBody {
  name?: string;
  contact_name?: string | null;
  contact_email?: string | null;
  brand_color?: string | null;
}

export interface ClientLink {
  id: string;
  client_id: string;
  label: string;
  created_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  last_viewed_at: string | null;
  view_count: number;
  active: boolean;
}

/** Returned once, at creation: the only time the link's address is known. */
export interface ClientLinkCreated extends ClientLink {
  token: string;
  path: string;
  url: string;
}

export interface ClientUsageTotals {
  runs: number;
  trials: number;
  compute_seconds: number;
  predictions: number;
  storage_bytes: number;
}

export interface ClientUsageProject extends ClientUsageTotals {
  project_id: string;
  project: string;
}

export interface ClientUsageGroup {
  client_id: string | null;
  client: string;
  projects: ClientUsageProject[];
  totals: ClientUsageTotals;
}

export interface ClientUsage {
  month: string;
  clients: ClientUsageGroup[];
}

// ─── Automatic feature engineering ────────────────────────────────────────

export type AutoFeStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type AutoFeVerdict = 'helps' | 'neutral' | 'hurts' | 'skipped' | 'failed';

export interface AutoFeLimits {
  sample_rows: number;
  max_sample_rows: number;
  max_candidates: number;
  max_candidates_hard: number;
  time_budget_seconds: number;
  max_time_budget_seconds: number;
  max_cells: number;
  max_columns: number;
  min_rows: number;
}

export interface AutoFeLimitsRead {
  limits: AutoFeLimits;
  kinds: { id: string; onnx_supported: boolean }[];
  tasks: string[];
}

export interface AutoFeCandidate {
  id: string;
  kind: string;
  title: string;
  columns: string[];
  steps: PipelineSpecStep[];
  new_columns: string[];
  onnx_supported: boolean;
  onnx_reason: string | null;
  params: Record<string, string>;
  /** One English sentence on why this kind of column can help (the panel localises by kind). */
  why?: string;
}

export interface AutoFeCandidateResult {
  candidate: AutoFeCandidate;
  status: AutoFeVerdict;
  gain: number | null;
  score: number | null;
  fold_gains: number[];
  better_folds: number;
  explanation_code: string;
  explanation: string;
  error: string | null;
}

export interface AutoFeResult {
  task: string;
  metric: 'roc_auc' | 'f1_macro' | 'r2';
  baseline_score: number;
  baseline_std: number;
  candidates: AutoFeCandidateResult[];
  combined_ids: string[];
  combined_gain: number | null;
  rows_used: number;
  rows_total: number;
  elapsed_seconds: number;
  stopped_early: boolean;
  notes: { code: string; [k: string]: unknown }[];
  feature_columns: string[];
}

export interface AutoFeJob {
  id: string;
  project_id: string | null;
  data_source_id: string | null;
  target: string | null;
  task: string | null;
  status: AutoFeStatus;
  progress: { done: number; total: number; phase: string };
  limits: Record<string, number> | null;
  error: { code: string; message: string; params: Record<string, unknown> } | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  result?: AutoFeResult | null;
  summary?: { baseline_score: number | null; combined_gain: number | null; helpful: number };
}

export interface AutoFeStart {
  data_source_id: string;
  target: string;
  task?: string | null;
  existing_steps?: PipelineSpecStep[];
  sample_rows?: number;
  max_candidates?: number;
  time_budget_seconds?: number;
}

export interface AutoFeKept {
  steps: PipelineSpecStep[];
  candidates: string[];
  new_columns: string[];
  onnx: { id: string; reason: string | null }[];
}

// ---------------------------------------------------------------------------
// EU compliance pack (documentation support, not legal advice)
// ---------------------------------------------------------------------------

export type RiskCategory = 'prohibited' | 'high' | 'limited' | 'minimal';
export type RiskAnswer = 'yes' | 'no' | 'unsure';

export interface RiskQuestionnaire {
  version: string;
  answers: RiskAnswer[];
  disclaimer: string;
  scope_note: string;
  links: { id: 'ai_act' | 'gdpr' | 'commission'; url: string }[];
  stages: { id: string; title: string; questions: { id: string; text: string }[] }[];
}

export type AiRole = 'provider' | 'deployer';

export interface RiskItem {
  text: string;
  since: string;
  roles: AiRole[];
}

export interface OptOutState {
  columns?: string[] | null;
  count: number;
  excluded_rows: number;
}

export interface RiskResult {
  category: RiskCategory;
  name: string;
  role?: AiRole | null;
  items?: RiskItem[];
  gdpr_block?: string[];
  obligations: string[];
  notes: string[];
  disclaimer: string;
  links: { id: string; url: string }[];
  assessed_at?: string | null;
  version?: string | null;
}

export interface ComplianceText {
  intended_use: string | null;
  out_of_scope: string | null;
  limitations: string | null;
  human_oversight: string | null;
  contact: string | null;
}

export interface RecordKeepingSettings {
  log_inputs: boolean;
  log_outputs: boolean;
  retention_days: number | null;
  masked_columns: string[];
}

export interface ComplianceState {
  deployment_id: string;
  disclaimer: string;
  text: ComplianceText;
  risk: RiskResult | null;
  role?: AiRole | null;
  workspace_id?: string;
  opt_out?: OptOutState;
  risk_answers: Record<string, RiskAnswer>;
  has_decision_rule: boolean;
  record_keeping: RecordKeepingSettings & { max_retention_days: number; export_max_rows: number };
  can_edit: boolean;
  can_admin: boolean;
}

export interface ComplianceCard {
  schema_version: number;
  generated_at: string;
  lang: 'en' | 'es';
  disclaimer: string;
  deployment: { id: string; slug: string; status: string; live_since: string | null };
  model: { name: string | null; version: number | null; algorithm: string | null; task: string | null };
  intended_use: ComplianceText;
  training: {
    trained_by: string | null;
    trained_at: string | null;
    pipeline_steps: string[];
    validation: { folds: number | null; strategy: string | null; train_size: number | null };
  } | null;
  data: { target?: string | null; n_rows?: number | null; n_features?: number | null; source?: { name: string } } | null;
  performance: { metrics: Record<string, number>; baseline: Record<string, number> | null } | null;
  explainability: { top_features: { column: string; importance: number }[] } | null;
  fairness: { attributes: { column: string; overall: string }[] } | null;
  monitoring: {
    drift_monitoring: boolean;
    open_drift_alerts: number;
    predictions_served: number;
    last_drift_check: string | null;
  };
  approvals: { promoted_by: string | null; promoted_at: string | null; approvers: { name: string | null }[] };
  record_keeping: RecordKeepingSettings;
  risk: RiskResult | null;
  missing: string[];
}

// -- Workspace SSO, audit export and workspace keys ----------------------------

export type SsoRole = 'viewer' | 'member' | 'data_scientist' | 'ml_engineer';

export interface SsoConfig {
  configured: boolean;
  enabled: boolean;
  issuer: string | null;
  client_id: string | null;
  client_secret_set: boolean;
  allowed_domains: string[];
  default_role: string;
  enforce_sso: boolean;
  /** Register this exact URL at the identity provider. */
  redirect_uri: string | null;
  available: boolean;
}

export interface SsoConfigWrite {
  issuer: string;
  client_id: string;
  /** Required the first time; omit to keep the stored secret. */
  client_secret?: string | null;
  allowed_domains: string[];
  default_role: SsoRole;
  enabled: boolean;
  enforce_sso: boolean;
}

export interface SsoDiscover {
  sso: boolean;
  enforced: boolean;
}

export type AuditExportFormat = 'csv' | 'jsonl';

export interface AuditExportParams {
  format: AuditExportFormat;
  action?: string;
  since?: string;
  until?: string;
}

export interface WorkspaceApiKeyRead extends ApiKeyRead {
  owner_id: string | null;
  owner_email: string | null;
}

// ───────────────────────────── actions after prediction

export type ActionTrigger =
  | 'prediction.completed'
  | 'drift.alert'
  | 'retrain.finished'
  | 'deployment.error';
export type ActionKind =
  | 'webhook'
  | 'zapier'
  | 'make'
  | 'n8n'
  | 'slack'
  | 'telegram'
  | 'email'
  | 'teams'
  | 'pagerduty';

export interface ActionCatalog {
  triggers: ActionTrigger[];
  kinds: ActionKind[];
  operators: string[];
  retrain_outcomes: string[];
  placeholders: string[];
  default_template: string;
  limits: {
    template_chars: number;
    sample_rows: number;
    payload_bytes: number;
    deliveries_per_hour: number;
    deliveries_per_hour_per_rule: number;
    timeout_seconds: number;
    attempts: number;
  };
  signature: { algorithm: string; header: string; other_headers: string[] };
  samples: Record<string, Record<string, unknown>>;
}

export interface ActionDestination {
  id: string;
  workspace_id: string;
  name: string;
  kind: ActionKind;
  /** Host, end of the chat id or number of recipients: never a secret. */
  hint: string;
  has_secret: boolean;
  enabled: boolean;
  created_at: string | null;
  /** Only in the answer that created it. */
  signing_secret?: string;
}

export interface ActionDestinationInput {
  name: string;
  kind: ActionKind;
  url?: string | null;
  secret?: string | null;
  bot_token?: string | null;
  /** PagerDuty: the 32-character integration (routing) key of an Events API v2 service. */
  routing_key?: string | null;
  chat_id?: string | null;
  user_ids?: string[] | null;
  enabled?: boolean;
}

export interface ActionCondition {
  schedule_id?: string;
  column?: string;
  op?: string;
  value?: string | number;
  min_rows?: number;
  min_psi?: number;
  outcomes?: string[];
}

export interface ActionRule {
  id: string;
  workspace_id: string;
  deployment_id: string;
  deployment_slug: string | null;
  name: string;
  trigger: ActionTrigger;
  condition: ActionCondition;
  condition_text: string;
  destination: { id: string; name: string; kind: ActionKind; enabled: boolean } | null;
  template: string | null;
  sample_rows: number;
  cooldown_minutes: number;
  enabled: boolean;
  last_fired_at: string | null;
  last_status: string | null;
  created_at: string | null;
}

export interface ActionRuleInput {
  name: string;
  trigger: ActionTrigger;
  condition: ActionCondition;
  destination_id: string;
  template?: string | null;
  sample_rows?: number;
  cooldown_minutes?: number;
  enabled?: boolean;
}

export interface ActionDelivery {
  id: string;
  rule_id: string;
  rule_name: string | null;
  deployment_id: string;
  destination_kind: ActionKind;
  event: string;
  status: 'sent' | 'failed' | 'skipped';
  attempts: number;
  http_status: number | null;
  error_code: string | null;
  error_params: Record<string, unknown>;
  is_test: boolean;
  message: string | null;
  created_at: string | null;
  finished_at: string | null;
  retryable: boolean;
}

export interface ActionTestResult {
  ok: boolean;
  error_code: string | null;
  error_params: Record<string, unknown>;
  http_status: number | null;
}

/** A request to put a model in front of traffic (model approvals). */
export type ModelApprovalKind = 'go_live' | 'promote_challenger';
export type ModelApprovalState = 'pending' | 'approved' | 'rejected' | 'cancelled';
export interface ApprovalPerson {
  id: string;
  name: string;
  email: string;
}
export interface ModelApproval {
  id: string;
  workspace_id: string;
  deployment_id: string;
  kind: ModelApprovalKind;
  state: ModelApprovalState;
  model_label: string | null;
  challenger_id: string | null;
  request_note: string | null;
  requested_by: ApprovalPerson | null;
  decided_by: ApprovalPerson | null;
  decided_at: string | null;
  decision_reason: string | null;
  created_at: string | null;
  can_decide: boolean;
}
export interface ApprovalSettings {
  required: boolean;
  approver_ids: string[];
  approvers: (ApprovalPerson & { kind: 'admin' | 'designated' })[];
  plan_allows: boolean;
}

/** Independent model validation (segregation of duties). */
export type ValidationState = 'open' | 'approved' | 'approved_conditions' | 'rejected';
export type FindingSeverity = 'high' | 'medium' | 'low';
export type FindingStatus = 'open' | 'responded' | 'closed';
export type ValidationDecision = 'approve' | 'approve_with_conditions' | 'reject';
export interface ValidationFinding {
  id: string;
  validation_id: string;
  seq: number;
  severity: FindingSeverity;
  text: string;
  due_date: string | null;
  overdue: boolean;
  owner: ApprovalPerson | null;
  created_by: ApprovalPerson | null;
  created_at: string | null;
  status: FindingStatus;
  response: string | null;
  closed_by: ApprovalPerson | null;
  closed_at: string | null;
}
export interface ValidationEventRow {
  id: string;
  kind: string;
  actor: ApprovalPerson | null;
  at: string | null;
  payload: Record<string, unknown> | null;
  hash: string;
}
export interface ModelValidation {
  id: string;
  workspace_id: string;
  pipeline_id: string | null;
  registered_model_version_id: string | null;
  model_label: string | null;
  state: ValidationState;
  requested_by: ApprovalPerson | null;
  request_note: string | null;
  created_at: string | null;
  decided_by: ApprovalPerson | null;
  decided_at: string | null;
  rationale: string | null;
  conditions: { seq: number; severity: FindingSeverity; text: string; due_date: string | null }[] | null;
  builders: ApprovalPerson[];
  counts: { findings: number; open: number; open_high: number };
  can_validate: boolean;
  is_builder: boolean;
  findings?: ValidationFinding[];
  events?: ValidationEventRow[];
  chain_ok?: boolean;
}
export interface ValidationOverride {
  id: string;
  action: string | null;
  reason: string | null;
  slug: string | null;
  model: string | null;
  pipeline_id: string | null;
  deployment_id: string | null;
  by: ApprovalPerson | null;
  at: string | null;
}
export interface DeploymentValidation {
  deployment_id: string;
  endpoint_slug: string;
  pipeline_id: string | null;
  registered_model_version_id: string | null;
  required: boolean;
  status: 'not_required' | 'none' | ValidationState;
  validation: ModelValidation | null;
  open_validation_id: string | null;
  override: ValidationOverride | null;
  is_validator: boolean;
  validators: ApprovalPerson[];
  project_scoped: boolean;
}
/** Workspace settings of independent model validation (who validates, which projects). */
export interface ModelValidationSettings {
  required: boolean;
  project_ids: string[];
  validator_ids: string[];
  validators: ApprovalPerson[];
}

/** A saved batch job: a named way of scoring a file. */
export interface BatchDefinition {
  id: string;
  deployment_id: string;
  name: string;
  description: string | null;
  ignore_extra_columns: boolean;
  run_count: number;
  last_run_at: string | null;
  created_at: string | null;
}

/** A deployed model scored against a file of real outcomes. */
export interface HoldoutEvaluation {
  id: string;
  deployment_id: string;
  filename: string | null;
  target: string;
  task: 'classification' | 'regression';
  n_rows: number;
  metrics: Record<string, number | null>;
  verdict: 'better' | 'similar' | 'worse' | 'unknown' | null;
  created_at: string | null;
  details?: {
    classes?: string[];
    confusion?: number[][];
    rows_without_outcome?: number;
    duplicate_rows?: number;
    warnings?: string[];
    training_metrics?: Record<string, number>;
  };
}

/** The public status page document. */
export type StatusComponentId = 'web' | 'api' | 'predictions' | 'training' | 'email';
export type StatusState = 'operational' | 'degraded' | 'down' | 'unknown';
export interface StatusIncidentUpdate {
  status: StatusIncidentState;
  message: { en: string; es: string };
  at: string;
}
export type StatusIncidentState = 'investigating' | 'identified' | 'monitoring' | 'resolved';
export interface StatusIncident {
  id: string;
  title: { en: string; es: string };
  impact: 'minor' | 'major';
  status: StatusIncidentState;
  components: StatusComponentId[];
  created_at: string;
  resolved_at: string | null;
  updates: StatusIncidentUpdate[];
}
export interface PublicStatus {
  state: StatusState;
  updated_at: string;
  components: {
    id: StatusComponentId;
    state: StatusState;
    latency_ms: number | null;
    uptime_90d: number | null;
    days: { day: string; uptime: number | null; state: 'up' | 'degraded' | 'down' | null }[];
  }[];
  incidents: StatusIncident[];
}
export interface StatusIncidentInput {
  title_en: string;
  title_es: string;
  message_en: string;
  message_es: string;
  impact: 'minor' | 'major';
  components: StatusComponentId[];
}

// ─── Key drivers ("why did it change") and saved summaries ───────────────

export type DriversAgg = 'sum' | 'count' | 'ratio';
export type DriversBasis = 'auto' | 'previous' | 'year_ago';
export type DriversUnit = 'week' | 'month' | 'quarter';

export interface DriversSideInput {
  date_from?: string;
  date_to?: string;
  equals?: Record<string, string>;
}

export type DriversCompare =
  | { mode: 'last_period'; unit: DriversUnit; basis?: DriversBasis }
  | { mode: 'trailing'; days: number; basis?: Exclude<DriversBasis, 'auto'> }
  | { mode: 'custom'; baseline: DriversSideInput; current: DriversSideInput };

export interface DriversConfig {
  metric: { column: string | null; agg: DriversAgg; label?: string | null; denominator?: string | null };
  /** Slug of an approved metric definition; it replaces `metric` (the server derives the columns). */
  metric_definition?: string;
  /** Price-volume-mix bridge of a sum of revenue: the quantity column and, optionally, the product column. */
  pvm?: { quantity: string; product?: string | null } | null;
  date_column: string | null;
  compare: DriversCompare;
  dimensions: string[] | null;
  max_depth: number;
  min_support: number;
  top: number;
}

export interface DriversColumn {
  name: string;
  kind: 'numeric' | 'categorical' | 'datetime' | 'boolean';
  unique: number;
  values?: string[];
}

export interface DriversSchema {
  columns: DriversColumn[];
  metrics: string[];
  date_columns: string[];
  dimensions: string[];
  quantity_columns?: string[];
  product_columns?: string[];
  rows: number;
  llm_available: boolean;
  limits: { max_depth: number; max_dimensions: number; max_top: number; aggs: string[]; units: string[] };
}

export interface DriversSegment {
  conditions: { column: string; value: string }[];
  baseline: number;
  current: number;
  change: number;
  pct_change: number | null;
  share_of_change: number | null;
  support: number;
  kind: 'new' | 'gone' | 'moved';
  /** Ratio metrics only: the part of `change` due to its own value and to its weight in the total. */
  rate_effect?: number;
  mix_effect?: number;
}

export interface DriversPvmProduct {
  product: string;
  kind: 'moved' | 'new' | 'gone' | 'unpriced';
  price: number;
  volume_mix: number;
  change: number;
}

export interface DriversPvm {
  baseline: number;
  current: number;
  change: number;
  price: number;
  volume: number;
  mix: number;
  new: number;
  lost: number;
  residual: number;
  quantity_baseline: number;
  quantity_current: number;
  avg_price_baseline: number | null;
  avg_price_current: number | null;
  quantity_column: string;
  product_column: string | null;
  products: DriversPvmProduct[];
}

export interface DriversWaterfallItem {
  kind: 'start' | 'delta' | 'other' | 'end';
  label: string;
  value: number;
  segment?: number;
}

export interface DriversAnalysis {
  version: number;
  metric: { label: string; agg: DriversAgg; column: string | null; denominator?: string | null };
  /** Set when the number comes from an approved metric definition. */
  metric_definition?: {
    slug: string;
    name: string;
    version: number;
    approved_by: string | null;
    unit: string | null;
    currency: string | null;
  };
  /** What the "before" side is: the previous period or the same period a year earlier. */
  basis?: { kind: 'previous' | 'year_ago' | 'custom'; requested: DriversBasis | null };
  seasonality?: { previous_year_pct_change: number; repeats: boolean } | null;
  pvm?: DriversPvm | null;
  date_column: string | null;
  baseline: { label: string; rows: number; equals: Record<string, string> };
  current: { label: string; rows: number; equals: Record<string, string> };
  totals: { baseline: number; current: number; change: number; pct_change: number | null };
  dimensions_used: string[];
  segments: DriversSegment[];
  waterfall: DriversWaterfallItem[];
  rows_considered: number;
  truncated: boolean;
  warnings: string[];
}

export interface DriversSentence {
  text: string;
  /** `totals` or `segment:<index>` into `analysis.segments`. */
  refs: string[];
}

export interface DriversNarrative {
  source: 'template' | 'llm';
  language: string;
  sentences: DriversSentence[];
}

export interface DriversResult {
  config?: DriversConfig;
  analysis: DriversAnalysis;
  narrative: DriversNarrative;
  llm_fallback: 'no_llm' | 'llm_failed' | 'numbers_unverified' | null;
}

export interface DriverDigestLatest extends DriversResult {
  generated_at: string;
  trigger: 'schedule' | 'manual';
  delivery?: { email?: { status: string; sent: number } };
}

export interface DriverDigest {
  id: string;
  workspace_id: string;
  data_source_id: string;
  data_source_name: string | null;
  name: string;
  enabled: boolean;
  config: DriversConfig;
  timetable: PredTimetable;
  timezone: string;
  language: string;
  use_llm: boolean;
  delivery: { email?: { enabled: boolean; user_ids: string[] } };
  latest: DriverDigestLatest | null;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  last_error_code: string | null;
  last_error_params: Record<string, unknown>;
  consecutive_failures: number;
  created_at: string | null;
  created_by: string | null;
}

export interface DriverDigestInput {
  name: string;
  data_source_id: string;
  config: DriversConfig;
  timetable: PredTimetable;
  timezone: string;
  language: string;
  use_llm: boolean;
  delivery: { email: { enabled: boolean; user_ids: string[] } };
  enabled?: boolean;
}

/** The action rule of a deployment: the same yes/no cut-off in every output. */
export interface DecisionRule {
  trial_id: string;
  positive_class: string;
  threshold: number;
  /** `recommended`: most profitable cut-off for the saved numbers; `share`: same share of cases acted on. */
  mode?: 'recommended' | 'share';
  /** Set when the model changed: `recalculated`, or `saved` (that model had its own decision). */
  status?: 'recalculated' | 'saved';
  recalibrated_at?: string;
  previous_trial_id?: string | null;
  previous_threshold?: number | null;
  /** The model changed and the cut-off could not be recalculated: the rule is off until fixed. */
  needs_review?: string;
}

// ───────────────────────────── workspace ownership transfer

export type OwnershipTransferStatus = 'pending' | 'accepted' | 'declined' | 'cancelled' | 'expired';

export interface OwnershipTransfer {
  id: string;
  workspace_id: string;
  workspace_name: string;
  from_user_id: string;
  from_name: string;
  to_user_id: string | null;
  to_email: string;
  leave_workspace: boolean;
  status: OwnershipTransferStatus;
  expires_at: string;
  created_at: string;
  resolved_at: string | null;
}

export interface WorkspaceOwnership {
  owner_user_id: string | null;
  owner_name: string | null;
  owner_email: string | null;
  owner_active: boolean;
  you_are_owner: boolean;
  can_transfer: boolean;
  can_recover: boolean;
  pending: OwnershipTransfer | null;
}

export interface OwnershipImpactItem {
  id: string;
  name: string;
  kind?: string | null;
  prefix?: string | null;
}

export interface OwnershipImpact {
  api_keys_to_revoke: OwnershipImpactItem[];
  connections_to_reconnect: OwnershipImpactItem[];
  secrets_to_replace: OwnershipImpactItem[];
  expires_in_days: number;
}

export interface OwnershipProposeBody {
  to_user_id?: string;
  to_email?: string;
  leave_workspace: boolean;
  confirm_impact: boolean;
}

/** Evidence pack of a deployment (signed ZIP for auditors). */
export type EvidencePackStatus = 'queued' | 'running' | 'succeeded' | 'failed';

export interface EvidenceProviderInfo {
  provider: string;
  title: string;
  status: 'ok' | 'empty' | 'failed';
  note: string | null;
  files: number;
}

export interface EvidencePack {
  id: string;
  workspace_id: string;
  deployment_id: string;
  pipeline_id: string | null;
  period_start: string;
  period_end: string;
  lang: 'en' | 'es';
  status: EvidencePackStatus;
  size_bytes: number | null;
  sha256: string | null;
  manifest_sha256: string | null;
  key_id: string | null;
  file_count: number | null;
  chain_head: { scope?: string; status?: string; seq?: number; hash?: string } | null;
  providers: EvidenceProviderInfo[] | null;
  error_code: string | null;
  requested_by: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface EvidencePackCreate {
  period_start?: string;
  period_end?: string;
  pipeline_id?: string;
  lang: 'en' | 'es';
}

export type EvidenceVerifyStatus = 'intact' | 'altered' | 'unverified_key' | 'invalid';

export interface EvidenceVerifyResult {
  status: EvidenceVerifyStatus;
  reasons: string[];
  zip_sha256?: string;
  signature: {
    present: boolean;
    valid: boolean;
    key_id: string | null;
    key_matches_server: boolean | null;
  };
  manifest: {
    pack_id: string | null;
    generated_at: string | null;
    deployment_id: string | null;
    period: { start: string; end: string } | null;
    file_count: number;
  } | null;
  files: { total: number; ok: number; modified: string[]; missing: string[]; extra: string[] };
}

// ---- Optimization (hyperparameter studies)

export interface HpoParam {
  name: string;
  type: 'float' | 'int' | 'categorical' | 'bool';
  low?: number;
  high?: number;
  log?: boolean;
  step?: number | null;
  choices?: (string | number | boolean)[];
  when?: { param: string; in: (string | number | boolean)[] } | null;
}

export interface HpoObjective {
  metric: string;
  direction: 'maximize' | 'minimize';
}

export interface HpoConstraint {
  metric: string;
  op: '<=' | '>=';
  value: number;
}

export interface HpoSpec {
  objectives: HpoObjective[];
  constraints?: HpoConstraint[];
  space: HpoParam[];
  sampler: { name: string; seed?: number | null };
  pruner?: { name: string; [k: string]: unknown } | null;
  budget: { max_trials: number; timeout_s?: number | null; parallelism: number };
  cv?: { folds?: number };
  resource?: string;
}

export interface HpoTrial {
  id: string;
  study_id: string;
  number: number;
  state: 'running' | 'complete' | 'pruned' | 'fail';
  params: Record<string, string | number | boolean>;
  values: number[] | null;
  metrics: Record<string, number>;
  intermediate: Record<string, number>;
  feasible: boolean;
  error: string | null;
}

export interface HpoStudy {
  id: string;
  project_id: string;
  name: string;
  kind: 'model' | 'external';
  status: 'created' | 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  stop_reason: string | null;
  error_code: string | null;
  error_detail: string | null;
  source_run_id: string | null;
  source_trial_id: string | null;
  model_id: string | null;
  counts: { running: number; complete: number; pruned: number; fail: number; total: number };
  objectives: HpoObjective[];
  best: { number: number; value: number; params: Record<string, string | number | boolean> } | null;
  pareto_size: number | null;
  spec?: HpoSpec;
  best_trials?: HpoTrial[];
  final_trial?: { id: string; run_id: string; model_id: string } | null;
  created_at: string;
}

export interface HpoParallelRow {
  number: number;
  params: Record<string, string | number | boolean | null | undefined>;
  value: number | null;
  state: string;
}

export interface HpoAnalysis {
  history: { number: number; value: number | null; best_so_far: number | null; state: string; feasible?: boolean; values?: number[] | null }[];
  importance: Record<string, number>;
  parallel: { params: string[]; objective?: string; rows: HpoParallelRow[] };
  /** Intermediate values per trial: step (as text) to value. */
  curves: { number: number; state: string; steps: Record<string, number> }[];
  /** True when the study has several goals (the `best` list is then the Pareto front). */
  pareto?: boolean;
  best: HpoTrial[];
  counts: HpoStudy['counts'];
}

export interface HpoOptions {
  samplers: { name: string; available: boolean; multi_objective: boolean }[];
  pruners: string[];
  metrics: { metric: string; direction: 'maximize' | 'minimize' }[];
  measured_metrics: string[];
  limits: { max_trials: number; parallelism: number; timeout_s: number; folds: { default: number; min: number; max: number } };
  defaults: { max_trials: number; parallelism: number };
}

export interface HpoDefaults {
  task: string | null;
  model_id: string;
  supported: boolean;
  space: HpoParam[];
  objectives: HpoObjective[];
  sampler: string;
  folds: number;
  max_trials: number;
}

// ─── Model serving: dedicated runtimes, rollouts, async, streams, load test ───

export type ServingMode = 'in_process' | 'dedicated';
export type AutoscaleMetric = 'cpu' | 'rps' | 'latency';
export type ServingRuntimeStatus = 'unknown' | 'ready' | 'starting' | 'unreachable' | 'stopped';
export type ServingLauncher = 'external' | 'process';

/** A separate serving process (or pool of replicas) that answers for one or more deployments. */
export interface ServingRuntime {
  id: string;
  workspace_id: string;
  name: string;
  min_replicas: number;
  max_replicas: number;
  scale_to_zero: boolean;
  autoscale_metric: AutoscaleMetric;
  autoscale_target: number | null;
  gpu: boolean;
  gpu_count: number;
  /** CPU cores per replica. */
  cpu: number;
  memory_mb: number;
  max_models: number;
  /** The compute pool the runtime runs on (null: not placed on a pool). */
  compute_pool_id?: string | null;
  status: ServingRuntimeStatus;
  status_detail: string | null;
  checked_at: string | null;
  created_at: string;
  /** The compute pool the runtime runs on (null: operator-run or local process). */
  compute_pool_id?: string | null;
  deployments: { id: string; endpoint_slug: string; status: string }[];
  engine?: ServingRuntimeEngine;
  engine_config?: VllmEngineConfig | null;
  gpu_pool_id?: string | null;
}

export type ServingRuntimeEngine = 'standard' | 'vllm';

export interface VllmEngineConfig {
  model?: string;
  served_model_name?: string;
  max_model_len?: number | null;
  dtype?: 'auto' | 'half' | 'float16' | 'bfloat16' | 'float32';
  quantization?: 'awq' | 'gptq' | 'fp8' | 'bitsandbytes' | null;
  tensor_parallel_size?: number;
  gpu_memory_utilization?: number;
  image?: string | null;
  registered_model_version_id?: string | null;
}

export interface ServingRuntimeList {
  items: ServingRuntime[];
  launcher: ServingLauncher;
  limits: {
    max_serving_runtimes: number | null;
    max_runtime_replicas: number | null;
    gpu_allowed: boolean;
    runtimes: number;
  };
}

export interface ServingRuntimeBody {
  name?: string;
  min_replicas?: number;
  max_replicas?: number;
  scale_to_zero?: boolean;
  autoscale_metric?: AutoscaleMetric;
  autoscale_target?: number | null;
  gpu?: boolean;
  gpu_count?: number;
  cpu?: number;
  memory_mb?: number;
  max_models?: number;
  engine?: ServingRuntimeEngine;
  engine_config?: VllmEngineConfig | null;
  gpu_pool_id?: string | null;
}

export interface ServingRuntimeLlm {
  provider: { kind: string; protocol: string; base_url: string; model: string };
  served_model_name: string;
  model: string;
  runtime_url: string;
}

export interface ApplyToTargetResult {
  target_id: string;
  namespace: string;
  applied: string[];
}

export interface ServingRuntimeHealth {
  status: ServingRuntimeStatus;
  ready: boolean;
  models_loaded: number | null;
  detail: string | null;
  checked_at: string | null;
}

export type ManifestFormat = 'kubernetes' | 'compose';

export interface ServingBatching {
  enabled: boolean;
  max_rows: number;
  window_ms: number;
}

export interface ServingSloTargets {
  p95_ms: number | null;
  /** Share of failed requests, 0..1. */
  error_rate: number | null;
  window_seconds: number;
}

export interface DeploymentServingConfig {
  mode: ServingMode;
  runtime_id: string | null;
  fallback_in_process: boolean;
  batching: ServingBatching;
  slo: ServingSloTargets;
}

export interface DeploymentServingConfigUpdate {
  mode?: ServingMode;
  runtime_id?: string | null;
  fallback_in_process?: boolean;
  batching?: Partial<ServingBatching>;
  slo?: Partial<ServingSloTargets>;
}

export type SloState = 'off' | 'no_data' | 'ok' | 'breach';

export interface SloStatus {
  state: SloState;
  window_seconds: number;
  requests: number;
  error_rate: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  targets: { p95_ms: number | null; error_rate: number | null };
  breached_at: string | null;
}

export type RolloutStrategy = 'canary' | 'blue_green';
export type RolloutState =
  | 'running'
  | 'paused'
  | 'verifying'
  | 'completed'
  | 'rolled_back'
  | 'cancelled';
export type RolloutReason =
  | 'error_rate_above_guard'
  | 'latency_above_guard'
  | 'manual'
  | 'challenger_removed'
  | 'promotion_failed';
export type RolloutEvent =
  | 'started'
  | 'step'
  | 'promoted'
  | 'completed'
  | 'rolled_back'
  | 'paused'
  | 'resumed';

export interface RolloutGuard {
  max_error_rate: number | null;
  max_p95_ms: number | null;
  min_requests: number;
}

export interface Rollout {
  id: string;
  deployment_id: string;
  challenger_id: string | null;
  challenger_pipeline_id: string | null;
  champion_pipeline_id: string | null;
  strategy: RolloutStrategy;
  steps: number[];
  step_index: number;
  current_percent: number;
  step_seconds: number;
  step_started_at: string | null;
  state: RolloutState;
  guard: RolloutGuard;
  last_check: { requests: number; error_rate: number | null; p95_ms: number | null; at: string } | null;
  reason: RolloutReason | null;
  history: { at: string; event: RolloutEvent; percent?: number; detail?: string }[];
  created_by: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface RolloutStartBody {
  challenger_id: string;
  strategy: RolloutStrategy;
  steps?: number[];
  step_seconds?: number;
  guard?: Partial<RolloutGuard>;
}

export type RolloutAction = 'pause' | 'resume' | 'advance' | 'rollback';

export interface LoadTestReport {
  requests: number;
  ok: number;
  errors: number;
  concurrency: number;
  duration_ms: number;
  rps: number;
  latency_ms: {
    min: number | null;
    mean: number | null;
    p50: number | null;
    p95: number | null;
    p99: number | null;
    max: number | null;
  };
  backend: ServingMode;
  error_samples: string[];
  at: string;
}

export interface LoadTestBody {
  requests: number;
  concurrency: number;
  rows?: Record<string, unknown>[];
}

export interface DeploymentServing {
  deployment_id: string;
  config: DeploymentServingConfig;
  runtime: ServingRuntime | null;
  slo: SloStatus;
  /** The active rollout, else the latest one. */
  rollout: Rollout | null;
  last_load_test: LoadTestReport | null;
  launcher: ServingLauncher;
}

export type AsyncPredictionStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'expired';

export interface AsyncPrediction {
  id: string;
  deployment_id: string;
  status: AsyncPredictionStatus;
  n_rows: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  expires_at: string | null;
  callback_url: string | null;
  callback_status: null | 'delivered' | 'failed';
  result?: {
    predictions: unknown[];
    model: unknown;
    latency_ms: number | null;
    request_id: string;
  } | null;
  error: { code: string; message: string } | null;
}

export type StreamKind = 'platform' | 'redis_streams' | 'kafka';
export type StreamState = 'stopped' | 'running' | 'error';

export interface StreamConsumer {
  id: string;
  deployment_id: string;
  name: string;
  kind: StreamKind;
  input: string;
  output: string | null;
  group: string;
  start: 'latest' | 'earliest';
  max_batch: number;
  max_per_second: number;
  hosts: string | null;
  has_secret: boolean;
  enabled: boolean;
  state: StreamState;
  processed_messages: number;
  processed_rows: number;
  error_count: number;
  last_error: string | null;
  last_message_at: string | null;
  created_at: string;
}

export interface StreamConsumerList {
  items: StreamConsumer[];
  limits: { max_stream_consumers: number | null; consumers: number };
  platform_available: boolean;
  kafka_available: boolean;
}

export interface StreamConsumerCreate {
  name: string;
  kind: StreamKind;
  input: string;
  output?: string;
  group?: string;
  start?: 'latest' | 'earliest';
  max_batch?: number;
  max_per_second?: number;
  url?: string;
  username?: string;
  password?: string;
  security_protocol?: string;
}

export interface StreamConsumerUpdate {
  name?: string;
  output?: string | null;
  max_batch?: number;
  max_per_second?: number;
  enabled?: boolean;
}

// ─────────────────────────────────────────── Wave 13: notebook servers, versions, jobs

export type NotebookServerStatus =
  | 'pending'
  | 'starting'
  | 'running'
  | 'stopping'
  | 'stopped'
  | 'failed';
export type NotebookServerFlavor = 'jupyterlab' | 'code-server';
export type NotebookServerAccess = 'full' | 'read_only';

export interface NotebookServer {
  id: string;
  workspace_id: string;
  user_id: string;
  name: string;
  status: NotebookServerStatus;
  runtime: string;
  flavor: NotebookServerFlavor;
  size: string;
  cpu: number;
  memory_mb: number;
  gpu: number;
  access: NotebookServerAccess;
  /** SSH was asked for at start (VS Code Remote-SSH, `mymlflow ssh`). */
  ssh_enabled?: boolean;
  agent_id: string | null;
  agent_name: string | null;
  home_volume: string;
  idle_timeout_seconds: number;
  idle_for_seconds: number | null;
  idle_stop_in_seconds: number | null;
  started_at: string | null;
  stopped_at: string | null;
  stop_reason: string | null;
  connected: boolean;
  error: string | null;
  created_at: string | null;
}

export interface NotebookServerSize {
  name: string;
  cpu: number;
  memory_mb: number;
  gpu: number;
  label: string;
  available: boolean;
  /** plan_cpu | plan_memory | plan_gpu | agent_cpu | agent_memory | agent_gpu */
  reason: string | null;
}

export interface NotebookServerSizes {
  sizes: NotebookServerSize[];
  flavors: NotebookServerFlavor[];
  idle: { default: number; min: number; max: number };
}

export interface NotebookServerUsage {
  servers_active: number;
  servers_cap: number | null;
  hours_used: number;
  hours_cap: number | null;
  runs_used: number;
  runs_cap: number | null;
}

export interface NotebookServerStart {
  size: string;
  flavor?: NotebookServerFlavor;
  agent_id?: string | null;
  idle_timeout_seconds?: number | null;
  access?: NotebookServerAccess;
  name?: string | null;
  /** OpenSSH public keys allowed to log in; non-empty turns SSH on. */
  ssh_public_keys?: string[] | null;
}

/** GET /notebook-servers/{id}/connect: how an IDE reaches the server. */
export interface NotebookServerConnect {
  server_id: string;
  status: NotebookServerStatus;
  flavor: NotebookServerFlavor;
  vscode: { available: boolean; reason_code: string | null };
  ssh: {
    enabled: boolean;
    available: boolean;
    reason_code: string | null;
    user: string;
    host_alias: string;
    proxy_command: string;
    ssh_config: string;
    vscode_remote_uri: string;
  };
  open_endpoint: string;
}

export interface NotebookServerOpen {
  url: string;
  expires_in: number;
  origin: string | null;
}

export interface NotebookLiteKey {
  key: string;
  expires_at: string;
  scopes: string[];
}

export interface NotebookVersion {
  notebook_id: string;
  version: number;
  sha256: string;
  size_bytes: number;
  source: 'save' | 'git' | 'restore' | 'upload';
  message: string | null;
  created_by: string | null;
  created_at: string | null;
}

export interface NotebookVersionContent extends NotebookVersion {
  content: Record<string, unknown>;
}

export interface NotebookCellChange {
  op: 'added' | 'removed' | 'changed';
  index: number;
  cell_type: string;
  diff?: string;
}

export interface NotebookVersionDiff {
  from: number;
  to: number;
  changes: NotebookCellChange[];
}

export interface NotebookParameter {
  type: 'boolean' | 'integer' | 'number' | 'string' | 'array' | 'object' | 'null' | 'unknown';
  default: unknown;
}

export interface NotebookParameters {
  notebook_id: string;
  parameters: Record<string, NotebookParameter>;
}

export type NotebookRunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface NotebookRun {
  id: string;
  workspace_id: string;
  notebook_id: string;
  version: number | null;
  agent_id: string | null;
  status: NotebookRunStatus;
  trigger: string;
  parameters: Record<string, unknown>;
  schedule_id: string | null;
  has_output: boolean;
  output_sha256: string | null;
  output_bytes: number | null;
  error_cells: number;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  created_at: string | null;
  created_by: string | null;
}

export interface NotebookGitResult {
  path: string;
  sha?: string | null;
  outputs_stripped?: boolean;
  changed?: boolean;
  version?: number;
}

export interface NotebookPipelineStep {
  kind: 'notebook';
  name: string;
  runner: string;
  notebook_id: string;
  version: number;
  kernel: string;
  parameters: Record<string, NotebookParameter>;
  inputs: { parameters: Record<string, unknown> };
  outputs: Record<string, string>;
  resources: Record<string, string>;
  code_cells: number;
}

export interface DeviceApproveResult {
  status: 'approved' | 'denied';
  client_name: string;
}


// ─── Deploy targets: where the customer runs the model ───

export type DeployTargetKind = 'kubernetes' | 'sagemaker' | 'azureml' | 'vertex' | 'cloudrun';
export type TargetAutoscaleMetric = 'cpu' | 'rps' | 'concurrency' | 'gpu' | 'none';
export type TargetDeploymentEngine = 'kit' | 'vllm' | 'image';
export type TargetDeploymentState = 'pending' | 'deploying' | 'ready' | 'degraded' | 'failed' | 'deleting';

export interface DeployTarget {
  id: string;
  workspace_id: string;
  name: string;
  kind: DeployTargetKind;
  /** Non-secret settings (api_server, namespace, region, project...). */
  config: Record<string, unknown>;
  credentials: 'stored' | 'ambient';
  status: 'unknown' | 'ok' | 'failed' | string;
  status_detail?: string | null;
  checked_at?: string | null;
  deployments?: number | null;
  kit_target?: string;
  autoscale_metrics: TargetAutoscaleMetric[];
  scale_to_zero: boolean;
  partial_traffic: boolean;
  created_at?: string | null;
}

export interface DeployTargetList {
  items: DeployTarget[];
  limits: {
    max_deploy_targets: number | null;
    max_target_deployments: number | null;
    max_target_replicas: number | null;
    max_gpu_pool_gpus: number | null;
    targets: number;
    deployments: number;
    ambient_credentials: boolean;
  };
  kinds: Array<{ kind: DeployTargetKind; kit_target: string; autoscale_metrics: TargetAutoscaleMetric[] }>;
}

export interface DeployTargetCreateBody {
  name: string;
  kind: DeployTargetKind;
  config: Record<string, unknown>;
  /** Secrets object, or `"ambient"` to use the server's own identity. */
  credentials: Record<string, string> | 'ambient';
}

export interface DeployTargetTestResult {
  ok: boolean;
  detail?: string | null;
  identity?: string | null;
  code?: string | null;
}

export interface TargetAutoscale {
  min_replicas: number;
  max_replicas: number;
  metric: TargetAutoscaleMetric;
  target?: number | null;
  scale_to_zero?: boolean;
}

export interface TargetResources {
  cpu?: number | null;
  memory_mb?: number | null;
  gpu_count?: number | null;
  gpu_type?: string | null;
  instance_type?: string | null;
}

export interface TargetRevision {
  id: string;
  seq: number;
  slot: string;
  label: string | null;
  ids: Record<string, unknown>;
  image: string | null;
  args: string[];
  env_names: string[];
  percent: number;
  state: 'live' | 'retired' | 'failed';
  note: string | null;
  created_at?: string | null;
}

export interface TargetDeployment {
  id: string;
  target_id: string;
  workspace_id: string;
  name: string;
  engine: TargetDeploymentEngine;
  state: TargetDeploymentState;
  state_detail?: string | null;
  target_name?: string | null;
  target_kind?: DeployTargetKind | null;
  last_sync_at?: string | null;
  endpoint_url: string | null;
  autoscale: TargetAutoscale | null;
  resources: TargetResources | null;
  gpu_pool_id: string | null;
  current_revision_id: string | null;
  external_deployment_id: string | null;
  observed?: Record<string, unknown> | null;
  revisions?: TargetRevision[];
  created_at?: string | null;
}

export interface TargetDeploymentList {
  items: TargetDeployment[];
  limits?: DeployTargetList['limits'];
}

export interface VllmDeployFields {
  model: string;
  max_model_len?: number | null;
  dtype?: VllmEngineConfig['dtype'];
  quantization?: VllmEngineConfig['quantization'];
}

export interface TargetDeployBody {
  name: string;
  engine: TargetDeploymentEngine;
  registered_model_version_id?: string;
  trial_id?: string;
  image?: string;
  resources?: TargetResources;
  autoscale?: TargetAutoscale;
  gpu_pool_id?: string | null;
  vllm?: VllmDeployFields;
  monitor?: boolean;
  note?: string;
}

/** Deploy answer; `monitor.key` shows once. */
export interface TargetDeploymentCreated extends TargetDeployment {
  monitor?: { id: string; key: string; key_prefix: string } | null;
}

export interface TargetRevisionBody {
  registered_model_version_id?: string;
  trial_id?: string;
  image?: string;
  traffic_percent: number;
  note?: string;
}

export interface TargetScalingBody {
  autoscale?: TargetAutoscale;
  resources?: TargetResources;
  gpu_pool_id?: string | null;
}

export interface GpuPool {
  id: string;
  workspace_id: string;
  name: string;
  accelerator: string;
  gpu_capacity: number;
  gpus_used: number;
  gpus_free: number;
  node_selector: Record<string, string>;
  created_at?: string | null;
}

export interface GpuPoolList {
  items: GpuPool[];
  limits?: { max_gpu_pool_gpus: number | null };
}

export interface GpuPoolBody {
  name?: string;
  accelerator?: string;
  gpu_capacity?: number;
  node_selector?: Record<string, string>;
}

export type EdgeQuantization = 'none' | 'dynamic_int8' | 'dynamic_uint8';

export interface EdgeExportPreview {
  size_before: number;
  size_after: number;
  ratio: number;
  effect?: string | null;
  parity: { agreement?: number | null; normalised_error?: number | null; passed: boolean };
  accepted?: boolean;
}

// ──────────────────────────────────────────────────────────── two-factor authentication

export type MfaFactorKind = 'totp' | 'webauthn';
/** What a sign-in may use as its second step. */
export type MfaMethod = 'totp' | 'webauthn' | 'recovery';

export interface MfaFactor {
  id: string;
  kind: MfaFactorKind;
  name: string;
  /** A passkey: a security key that also signs in without the password. */
  passkey?: boolean;
  created_at: string;
  last_used_at: string | null;
}

/** GET /auth/mfa */
export interface MfaStatus {
  enabled: boolean;
  methods: string[];
  factors: MfaFactor[];
  recovery_codes_left: number;
  webauthn_available: boolean;
  /** Names of the workspaces that require two-factor sign-in. */
  required_by: string[];
}

export interface TotpSetup {
  factor_id: string;
  /** Base32 secret, for typing into the app by hand. */
  secret: string;
  /** Render as a QR code. */
  otpauth_uri: string;
}

export interface MfaConfirmResult {
  factor: MfaFactor;
  /** Only with the first factor; shown once. */
  recovery_codes: string[];
}

export interface WebauthnOptions {
  /** `publicKey` options, binary fields as base64url. */
  options: Record<string, unknown>;
  /** Signed state: send back unchanged. */
  state: string;
}

/** POST /auth/login/mfa */
export interface LoginMfaRequest {
  mfa_token: string;
  code?: string;
  recovery_code?: string;
  webauthn?: { state: string; credential: Record<string, unknown> };
}

// ──────────────────────────────────────────────────────────── roles and permissions

export interface PermissionInfo {
  /** Stable key, e.g. `deployment.manage`. */
  key: string;
  /** read, write, operate, admin or owner. */
  tier: string;
}

export interface BuiltinRoleInfo {
  role: string;
  permissions: string[];
  /** May be given to a member and used as a custom role's base. */
  assignable: boolean;
}

export interface CustomRole {
  id: string;
  name: string;
  description: string | null;
  base_role: string;
  /** Effective permissions (the stored list within the base role). */
  permissions: string[];
  member_count: number;
}

export interface PermissionCatalogue {
  permissions: PermissionInfo[];
  roles: BuiltinRoleInfo[];
  custom_roles: CustomRole[];
}

export interface MyPermissions {
  role: string | null;
  custom_role_id: string | null;
  permissions: string[];
}

export interface CustomRoleWrite {
  name: string;
  description?: string | null;
  base_role: string;
  permissions: string[];
}

export interface GroupMapping {
  /** Group name or id exactly as the identity provider sends it. */
  group: string;
  role?: string | null;
  custom_role_id?: string | null;
}

export interface GroupMappings {
  mappings: GroupMapping[];
  group_role_sync: boolean;
}

export interface SecurityPolicy {
  require_mfa: boolean;
  sso_satisfies_mfa: boolean;
  group_role_sync: boolean;
}

// ──────────────────────────────────────────────────────────── SAML single sign-on

export interface SamlCertInfo {
  fingerprint_sha256: string;
  subject: string | null;
  not_after: string | null;
}

/** GET /workspaces/{ws}/saml (null until configured). */
export interface SamlConfig {
  enabled: boolean;
  idp_entity_id: string;
  idp_sso_url: string;
  idp_certs: SamlCertInfo[];
  /** The IdP's single-logout endpoint (null: sign-out stays local). */
  idp_slo_url: string | null;
  /** Sign our AuthnRequest and LogoutRequest with the SP key. */
  sign_requests: boolean;
  allowed_domains: string[];
  default_role: string;
  enforce_sso: boolean;
  allow_idp_initiated: boolean;
  email_attribute: string | null;
  name_attribute: string | null;
  groups_attribute: string | null;
  sp_entity_id: string;
  acs_url: string;
  metadata_url: string;
  login_url: string;
  /** Our single-logout endpoint, to register at the IdP. */
  slo_url: string;
  sp_cert_pem: string | null;
}

export interface SamlConfigWrite {
  enabled: boolean;
  idp_entity_id: string;
  idp_sso_url: string;
  /** PEM certificates; omit to keep the stored ones. */
  idp_certs?: string[];
  idp_slo_url?: string | null;
  sign_requests?: boolean;
  allowed_domains: string[];
  default_role: string;
  enforce_sso: boolean;
  allow_idp_initiated: boolean;
  email_attribute?: string | null;
  name_attribute?: string | null;
  groups_attribute?: string | null;
}

/** GET /workspaces/{ws}/saml/service-provider: the values to register at the IdP, before any save. */
export interface SamlServiceProvider {
  sp_entity_id: string;
  acs_url: string;
  metadata_url: string;
  login_url: string;
  slo_url: string;
}

/** POST /workspaces/{ws}/saml/metadata: the parsed IdP metadata (not saved). */
export interface SamlMetadataResult {
  idp_entity_id: string;
  idp_sso_url: string;
  idp_certs: string[];
  idp_slo_url: string | null;
}

// ──────────────────────────────────────────────────────────── SCIM provisioning

export interface ScimToken {
  id: string;
  name: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface ScimTokenList {
  base_url: string;
  tokens: ScimToken[];
}

export interface ScimTokenCreated extends ScimToken {
  /** Plaintext bearer token: shown once. */
  token: string;
}

// ───────────────────────────── managed compute (Kubernetes pools, quotas)

export type ComputePurpose = 'training' | 'automl' | 'notebooks' | 'serving';
export type ComputePriority = 'low' | 'normal' | 'high';

export interface ComputeCluster {
  id: string;
  workspace_id: string;
  name: string;
  kind: 'in_cluster' | 'kubeconfig';
  namespace: string;
  context: string | null;
  /** `unknown` until checked, then `ok` or `error`. */
  status: 'unknown' | 'ok' | 'error';
  status_detail: string | null;
  server_version: string | null;
  checked_at: string | null;
  created_at: string;
  pools: number;
}

export interface ComputeClusterCreate {
  name: string;
  kind: 'in_cluster' | 'kubeconfig';
  kubeconfig?: string;
  context?: string;
  namespace?: string;
}

export interface ComputeClusterCheck {
  status: ComputeCluster['status'];
  detail: string | null;
  server_version: string | null;
  missing_permissions: string[];
}

export interface ComputeToleration {
  key?: string;
  operator?: 'Exists' | 'Equal';
  value?: string;
  effect?: 'NoSchedule' | 'PreferNoSchedule' | 'NoExecute';
}

export interface ComputePool {
  id: string;
  workspace_id: string;
  cluster_id: string;
  name: string;
  purposes: ComputePurpose[];
  image: string | null;
  cpu: number;
  memory_gb: number;
  gpu_count: number;
  gpu_type: string | null;
  gpu_resource: string;
  node_selector: Record<string, string>;
  tolerations: ComputeToleration[];
  spot: boolean;
  spot_provider: 'gke' | 'eks' | 'aks' | 'generic' | null;
  priority_class: string | null;
  min_nodes: number;
  max_nodes: number;
  idle_seconds: number;
  grace_seconds: number;
  max_queue_seconds: number;
  price_per_hour: number | null;
  enabled: boolean;
  created_at: string;
  /** Active nodes by status (`launching`, `running`, `idle`, `draining`). */
  nodes: Record<string, number>;
  nodes_active: number;
  queued: number;
}

export type ComputePoolWrite = Partial<
  Omit<ComputePool, 'id' | 'workspace_id' | 'created_at' | 'nodes' | 'nodes_active' | 'queued'>
>;

export interface ComputePoolNode {
  id: string;
  pool_id: string;
  agent_id: string | null;
  k8s_name: string;
  status: 'launching' | 'running' | 'idle' | 'draining' | 'stopped' | 'preempted' | 'failed';
  job_id: string | null;
  project_id: string | null;
  reason: string | null;
  spot: boolean;
  cpu: number;
  memory_gb: number;
  gpu_count: number;
  launched_at: string | null;
  ready_at: string | null;
  last_busy_at: string | null;
  stopped_at: string | null;
}

export interface ComputeQueueItem {
  job_id: string;
  kind: string;
  created_at: string;
  project_id: string | null;
  project_name: string | null;
  priority: ComputePriority;
  /** Why it waits: `quota_cpu`, `quota_memory`, `quota_gpus`, `quota_jobs`, `pool_full`, `no_api_url`, `cluster_error`. */
  wait: string | null;
  gang_size: number;
  training_job_id: string | null;
  run_id: string | null;
}

export interface ComputeOverview {
  clusters: ComputeCluster[];
  pools: ComputePool[];
  limits: {
    max_compute_clusters: number | null;
    max_compute_pools: number | null;
    max_pool_nodes: number | null;
    max_pool_gpus: number | null;
  };
  server: {
    in_cluster_allowed: boolean;
    api_url_configured: boolean;
    notebook_runtime: string;
    spot_providers: string[];
  };
}

export interface ProjectComputeQuota {
  project_id: string;
  priority: ComputePriority;
  max_cpu: number | null;
  max_memory_gb: number | null;
  max_gpus: number | null;
  max_concurrent_jobs: number | null;
  trial_cpu: number | null;
  trial_memory_gb: number | null;
  max_concurrent_trials: number | null;
  is_default: boolean;
}

export type ProjectComputeQuotaWrite = Omit<ProjectComputeQuota, 'project_id' | 'is_default'>;

export interface ComputeProjectUsage {
  project_id: string;
  project_name: string;
  quota: ProjectComputeQuota;
  usage: {
    cpu: number;
    memory_gb: number;
    gpus: number;
    jobs: number;
    nodes: number;
    local_trials: number;
    gpu_hours_month: number;
  };
  queued: number;
}

export interface ComputeUsage {
  workspace_id: string;
  projects: ComputeProjectUsage[];
  nodes_active: number;
  max_pool_nodes: number | null;
}

// ---- collab-notebooks: live co-editing -------------------------------------

export interface CollabStatus {
  enabled: boolean;
  role: 'editor' | 'viewer';
  peers: { conn: string; user: { id: string; name: string }; color: string; role: 'editor' | 'viewer' }[];
  epoch: number;
  head: number;
  limits: { max_editors: number; max_peers: number; max_doc_bytes: number; autosave_seconds: number };
  server: { rooms: number; peers: number };
}

export interface CollabTicket {
  ticket: string;
  expires_in: number;
  ws_path: string;
  role: 'editor' | 'viewer';
}

export interface CollabComment {
  id: string;
  notebook_id: string;
  cell_id: string;
  parent_id: string | null;
  body: string;
  quote: string | null;
  author: { id: string; display_name: string | null; email: string } | null;
  mentions: { user_id: string; display_name: string | null; handle: string }[];
  created_at: string | null;
  edited_at: string | null;
  resolved: boolean;
  resolved_at: string | null;
  resolved_by: string | null;
  can_edit: boolean;
  can_resolve: boolean;
  can_delete: boolean;
}
