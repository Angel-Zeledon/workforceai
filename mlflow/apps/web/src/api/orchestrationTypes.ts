/** Types of the orchestration API (`/orchestration/*`): DAG pipelines, runs and triggers. */

export type StepStatus =
  | 'pending'
  | 'running'
  | 'waiting'
  | 'succeeded'
  | 'failed'
  | 'skipped'
  | 'cached'
  | 'cancelled'
  | 'reused';

export type RunStatus = 'queued' | 'running' | 'waiting' | 'succeeded' | 'failed' | 'cancelled';

export const ACTIVE_RUN_STATUSES: readonly RunStatus[] = ['queued', 'running', 'waiting'];

export interface RetryPolicy {
  max_attempts?: number;
  backoff_seconds?: number;
  backoff_factor?: number;
  max_backoff_seconds?: number;
}

export interface PipelineStep {
  id: string;
  type: string;
  name?: string;
  needs: string[];
  params: Record<string, unknown>;
  when?: string;
  foreach?: string;
  max_parallel?: number;
  retry?: RetryPolicy;
  timeout_seconds?: number;
  cache?: { enabled: boolean; ttl_seconds?: number };
  on_failure?: 'fail' | 'continue';
}

export interface RunParamDef {
  type: 'string' | 'number' | 'boolean' | 'list' | 'object';
  default?: unknown;
  required?: boolean;
  description?: string;
}

export interface PipelineDefinition {
  name: string;
  description?: string;
  params: Record<string, RunParamDef>;
  steps: PipelineStep[];
}

export interface ValidationIssue {
  code: string;
  step_id?: string | null;
  message?: string;
  params?: Record<string, unknown>;
}

export interface ValidateResult {
  valid: boolean;
  errors: ValidationIssue[];
  layers?: string[][];
  spec?: PipelineDefinition;
  yaml?: string;
  hash?: string;
}

export interface StepTypeParam {
  name: string;
  type: string;
  required?: boolean;
  description?: string;
  enum?: string[];
}

export interface StepTypeInfo {
  type: string;
  label?: string;
  description?: string;
  params_schema?: StepTypeParam[];
  cacheable?: boolean;
  side_effects?: boolean;
}

export interface OrchPipeline {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  enabled: boolean;
  current_version: number;
  spec_hash?: string | null;
  spec?: PipelineDefinition;
  created_at: string | null;
  updated_at?: string | null;
  last_run_status?: RunStatus | null;
  last_run_at?: string | null;
}

export interface OrchVersion {
  id: string;
  pipeline_id: string;
  version: number;
  spec?: PipelineDefinition;
  spec_hash: string;
  source: 'ui' | 'yaml' | 'sdk' | 'git' | string;
  note: string | null;
  created_at: string | null;
}

export interface StepRunArtifact {
  kind: string;
  id: string;
  label?: string;
}

export interface OrchStepRun {
  key: string;
  base_id: string;
  index: number | null;
  type: string;
  status: StepStatus;
  attempt: number;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  cache_hit: boolean;
  output: unknown;
  error: string | null;
  error_code: string | null;
  error_params: Record<string, unknown> | null;
  artifacts: StepRunArtifact[];
  depends_on: string[];
}

export interface OrchRun {
  id: string;
  workspace_id: string;
  pipeline_id: string;
  pipeline_name?: string | null;
  version: number;
  status: RunStatus;
  params: Record<string, unknown>;
  trigger_kind: string;
  trigger_ref: string | null;
  rerun_of: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
  error: string | null;
  steps?: OrchStepRun[];
  spec?: PipelineDefinition;
}

export type TriggerKind =
  | 'schedule'
  | 'data_arrival'
  | 'drift_alert'
  | 'webhook'
  | 'git_push'
  | 'monitor_alert'
  | 'slo_breach';

export const TRIGGER_KINDS: readonly TriggerKind[] = [
  'schedule',
  'data_arrival',
  'drift_alert',
  'webhook',
  'git_push',
  'monitor_alert',
  'slo_breach',
];

export interface OrchTrigger {
  id: string;
  pipeline_id: string;
  kind: TriggerKind;
  config: Record<string, unknown>;
  params: Record<string, unknown>;
  enabled: boolean;
  min_interval_seconds: number;
  last_fired_at: string | null;
  last_status: string | null;
  hook_url?: string | null;
  /** Returned once, on create / rotate. */
  secret?: string | null;
}

export type ExportFormat = 'yaml' | 'airflow' | 'prefect' | 'kubeflow' | 'github-actions' | 'gitlab-ci';

export const EXPORT_FORMATS: readonly ExportFormat[] = [
  'yaml',
  'airflow',
  'prefect',
  'kubeflow',
  'github-actions',
  'gitlab-ci',
];

export interface ExportResult {
  format: ExportFormat;
  filename: string;
  content: string;
}

export interface SchedulerStatus {
  enabled: boolean;
  leader: string | null;
  is_me: boolean;
  expires_at: string | null;
}

export interface OrchLimits {
  pipelines: { used: number; cap: number | null };
  steps_per_pipeline: { cap: number | null };
  runs_today: { used: number; cap: number | null };
  triggers: { used: number; cap: number | null };
}

export interface Paged<T> {
  items: T[];
  total?: number;
}
