/** Fleet operations: the fleet table, batch actions, runtime autoscaler, pod logs, runbooks, drift view. */

import { api } from '@/api/client';

export type FleetHealth = 'critical' | 'degraded' | 'healthy' | 'idle' | 'paused';
export type BudgetState = 'no_slo' | 'no_data' | 'ok' | 'warning' | 'critical' | 'exhausted';
export type DriftLevel = 'no_data' | 'stable' | 'moderate' | 'high';

export interface FleetPerson {
  id: string;
  name: string;
  email: string;
}

export interface FleetBudget {
  window_days: number;
  target_error_rate: number | null;
  requests: number;
  errors: number;
  allowed_errors: number | null;
  remaining_pct: number | null;
  burn_1h: number | null;
  burn_6h: number | null;
  state: BudgetState;
}

export interface FleetRow {
  id: string;
  slug: string;
  status: string;
  model: { name?: string; version?: number | null } | null;
  owner: FleetPerson | null;
  mode: 'in_process' | 'dedicated';
  runtime: {
    id: string;
    name: string;
    status: string | null;
    min_replicas: number;
    max_replicas: number;
    replicas: number | null;
    scale_to_zero: boolean;
    on_pool: boolean;
    autoscale_controller: boolean;
  } | null;
  slo: {
    state: string;
    p95_target_ms: number | null;
    error_target: number | null;
    breached_at: string | null;
  };
  budget: FleetBudget;
  latency: { p50_ms: number | null; p95_ms: number | null };
  traffic: {
    requests_30d: number;
    errors_30d: number;
    error_rate_30d: number | null;
    requests_24h: number;
    last_inference_at: string | null;
    total_requests: number;
    total_errors: number;
  };
  drift: { state: DriftLevel; metric: string | null; value: number | null; window_start: string | null };
  alerts: { open: number; latest: { id: string; name: string; metric: string; since: string | null } | null };
  cost: { last_30_days: number; this_month: number; currency: string; priced: boolean };
  rollout_active: boolean;
  runbooks: number;
  workflows: number;
  health: FleetHealth;
}

export interface FleetList {
  items: FleetRow[];
  total: number;
  limit: number;
  offset: number;
  facets: { health: Partial<Record<FleetHealth, number>> };
  summary: {
    endpoints: number;
    requests_30d: number;
    errors_30d: number;
    cost_30d: number;
    open_alerts: number;
    slo_breaches: number;
  };
  operator: { autoscaler: boolean };
  limits: { fleet_actions_per_day: number | null; fleet_actions_today: number; action_targets: number | null };
}

export interface FleetQuery {
  q?: string;
  health?: string;
  mode?: string;
  alerting?: boolean;
  sort?: string;
  order?: 'asc' | 'desc';
  limit?: number;
  offset?: number;
}

export type FleetActionKind = 'rollback' | 'scale' | 'pause' | 'resume';
export type FleetActionState =
  | 'pending_approval'
  | 'running'
  | 'done'
  | 'partial'
  | 'failed'
  | 'rejected'
  | 'cancelled';

export interface FleetTarget {
  kind: 'deployment' | 'runtime';
  id: string;
  label?: string;
}

export interface FleetPlanLine extends FleetTarget {
  will: string | null;
  skip: string | null;
}

export interface FleetResultLine extends FleetTarget {
  ok: boolean | null;
  code: string | null;
  detail: string | null;
}

export interface FleetActionBody {
  action: FleetActionKind;
  targets: FleetTarget[];
  params?: { min_replicas?: number; max_replicas?: number; replicas?: number; pipeline_id?: string };
  reason?: string;
  dry_run?: boolean;
}

export interface FleetPlan {
  dry_run: true;
  action: FleetActionKind;
  needs_approval: boolean;
  runnable: number;
  plan: FleetPlanLine[];
}

export interface FleetAction {
  id: string;
  workspace_id: string;
  action: FleetActionKind;
  state: FleetActionState;
  needs_approval: boolean;
  targets: FleetTarget[];
  params: Record<string, number | string>;
  plan: FleetPlanLine[];
  reason: string | null;
  requested_by: FleetPerson | null;
  requested_at: string | null;
  decided_by: FleetPerson | null;
  decided_at: string | null;
  decision_note: string | null;
  results: FleetResultLine[] | null;
  finished_at: string | null;
  can_decide: boolean | null;
}

export interface AutoscalePolicy {
  runtime_id: string;
  runtime: string;
  operator_enabled: boolean;
  enabled: boolean;
  active: boolean;
  on_pool: boolean;
  metric: string;
  target: number | null;
  min_replicas: number;
  max_replicas: number;
  scale_to_zero: boolean;
  idle_seconds: number;
  scale_up_cooldown_seconds: number;
  scale_down_cooldown_seconds: number;
  max_step: number;
  current_replicas: number | null;
  last_rps: number | null;
  last_decision: { desired: number; reason: string; from: number; at: string; changed: boolean } | null;
  last_scaled_at: string | null;
  last_checked_at: string | null;
  last_error: string | null;
  warning?: string | null;
}

export type AutoscaleUpdate = Partial<
  Pick<
    AutoscalePolicy,
    'enabled' | 'idle_seconds' | 'scale_up_cooldown_seconds' | 'scale_down_cooldown_seconds' | 'max_step'
  >
>;

export type PodScope = 'runtime' | 'node' | 'notebook';

export interface FleetPod {
  name: string;
  phase: string | null;
  ready: boolean;
  restarts: number;
  reason: string | null;
  node: string | null;
  ip: string | null;
  started_at: string | null;
  containers: string[];
}

export interface PodLogs {
  pod: string;
  container: string | null;
  previous: boolean;
  tail: number;
  lines: string[];
  truncated: boolean;
  note: string | null;
  max_lines: number;
}

export interface Runbook {
  id: string;
  workspace_id: string;
  deployment_id: string | null;
  match: string;
  title: string;
  steps: string[];
  url: string | null;
  owner: string | null;
  created_at: string | null;
}

export interface RunbookBody {
  title: string;
  match: string;
  steps: string[];
  url?: string | null;
  owner?: string | null;
  deployment_id?: string | null;
}

export interface BreachWorkflow {
  trigger_id: string;
  kind: 'monitor_alert' | 'slo_breach';
  pipeline_id: string;
  pipeline: string | null;
  rule_id: string | null;
  scope: 'deployment' | 'workspace';
  enabled: boolean;
  min_interval_seconds: number;
  last_status: string | null;
  last_run_id: string | null;
  last_fired_at: string | null;
}

export interface EmbeddingDriftPoint {
  window_start: string;
  rows: number;
  text_length_psi: number | null;
  text_token_js: number | null;
  text_oov_rate: number | null;
  embedding_centroid_distance: number | null;
  embedding_mmd: number | null;
}

export type EmbeddingMetric = Exclude<keyof EmbeddingDriftPoint, 'window_start' | 'rows'>;

export interface EmbeddingDrift {
  deployment_id: string;
  configured: boolean;
  text_columns: string[];
  embedding_columns: string[];
  granularity: string;
  guide: Record<EmbeddingMetric, { watch: number; alarm: number }>;
  series: EmbeddingDriftPoint[];
  latest: {
    window_start: string;
    levels: Record<EmbeddingMetric, 'no_data' | 'stable' | 'watch' | 'alarm'>;
    details: Record<string, unknown>;
  } | null;
  rules: { id: string; name: string; metric: string; threshold: number; enabled: boolean }[];
}

export const fleetApi = {
  list: (ws: string, q?: FleetQuery) =>
    api.get<FleetList>(`/workspaces/${ws}/fleet`, { params: q }).then((r) => r.data),
  plan: (ws: string, body: FleetActionBody) =>
    api
      .post<FleetPlan>(`/workspaces/${ws}/fleet/actions`, { ...body, dry_run: true })
      .then((r) => r.data),
  request: (ws: string, body: FleetActionBody) =>
    api.post<FleetAction>(`/workspaces/${ws}/fleet/actions`, { ...body, dry_run: false }).then((r) => r.data),
  actions: (ws: string, state?: string) =>
    api
      .get<{ items: FleetAction[] }>(`/workspaces/${ws}/fleet/actions`, { params: state ? { state } : undefined })
      .then((r) => r.data),
  approve: (id: string, reason?: string) =>
    api.post<FleetAction>(`/fleet/actions/${id}/approve`, { reason }).then((r) => r.data),
  reject: (id: string, reason?: string) =>
    api.post<FleetAction>(`/fleet/actions/${id}/reject`, { reason }).then((r) => r.data),
  cancel: (id: string) => api.post<FleetAction>(`/fleet/actions/${id}/cancel`).then((r) => r.data),

  autoscale: (runtimeId: string) =>
    api.get<AutoscalePolicy>(`/serving-runtimes/${runtimeId}/autoscale`).then((r) => r.data),
  setAutoscale: (runtimeId: string, body: AutoscaleUpdate) =>
    api.put<AutoscalePolicy>(`/serving-runtimes/${runtimeId}/autoscale`, body).then((r) => r.data),
  reconcile: (runtimeId: string) =>
    api
      .post<{ step: Record<string, unknown>; policy: AutoscalePolicy }>(
        `/serving-runtimes/${runtimeId}/autoscale/reconcile`,
      )
      .then((r) => r.data),

  pods: (ws: string, scope: PodScope, id: string) =>
    api
      .get<{ scope: PodScope; id: string; items: FleetPod[] }>(`/workspaces/${ws}/fleet/pods`, {
        params: { scope, id },
      })
      .then((r) => r.data),
  podLogs: (
    ws: string,
    pod: string,
    q: { scope: PodScope; id: string; tail?: number; container?: string; previous?: boolean },
  ) =>
    api
      .get<PodLogs>(`/workspaces/${ws}/fleet/pods/${encodeURIComponent(pod)}/logs`, { params: q })
      .then((r) => r.data),

  runbooks: (ws: string, params?: { deployment_id?: string; event?: string }) =>
    api
      .get<{ items: Runbook[]; limit: number | null }>(`/workspaces/${ws}/runbooks`, { params })
      .then((r) => r.data),
  createRunbook: (ws: string, body: RunbookBody) =>
    api.post<Runbook>(`/workspaces/${ws}/runbooks`, body).then((r) => r.data),
  updateRunbook: (id: string, body: Partial<RunbookBody>) =>
    api.patch<Runbook>(`/runbooks/${id}`, body).then((r) => r.data),
  removeRunbook: (id: string) => api.delete<void>(`/runbooks/${id}`).then((r) => r.data),

  workflows: (deploymentId: string) =>
    api
      .get<{ items: BreachWorkflow[]; limit: number | null }>(`/deployments/${deploymentId}/breach-workflows`)
      .then((r) => r.data),
  embeddingDrift: (deploymentId: string, days = 30) =>
    api
      .get<EmbeddingDrift>(`/deployments/${deploymentId}/embedding-drift`, { params: { days } })
      .then((r) => r.data),
};
