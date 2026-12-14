/** Prompt registry (versions, aliases, diff, render, lineage) and LLM traces (explorer, feedback, judges). */

import { api } from '@/api/client';

export type PromptKind = 'text' | 'chat';
export type PromptRole = 'system' | 'user' | 'assistant' | 'tool';

export interface PromptMessage {
  role: PromptRole;
  content: string;
}

export interface Prompt {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  tags: Record<string, string>;
  latest_version: number;
  /** Alias name -> version number. */
  aliases: Record<string, number>;
  created_at: string;
  updated_at: string;
}

export interface PromptVersionSummary {
  version: number;
  kind: PromptKind;
  commit_message: string | null;
  variables: string[];
  aliases: string[];
  created_at: string;
  created_by_name: string | null;
}

export interface PromptVersion {
  id: string;
  prompt_id: string;
  prompt_name: string;
  version: number;
  uri: string;
  kind: PromptKind;
  template: string | null;
  messages: PromptMessage[] | null;
  variables: string[];
  model_settings: Record<string, unknown> | null;
  commit_message: string | null;
  aliases: string[];
  is_latest: boolean;
  created_at: string;
  created_by: string | null;
  created_by_name: string | null;
}

export interface PromptDetail extends Prompt {
  versions: PromptVersionSummary[];
  latest: PromptVersion | null;
}

export interface PromptContent {
  kind?: PromptKind;
  template?: string;
  messages?: PromptMessage[];
  model_settings?: Record<string, unknown> | null;
  commit_message?: string;
}

export interface PromptCreate extends PromptContent {
  name: string;
  description?: string;
  tags?: Record<string, string>;
}

export type DiffOp = 'equal' | 'add' | 'remove';

export interface PromptDiff {
  from: number;
  to: number;
  kind_changed: boolean;
  lines: { op: DiffOp; text: string }[];
  added: number;
  removed: number;
  variables_added: string[];
  variables_removed: string[];
  model_settings_changes: { key: string; before: unknown; after: unknown }[];
  commit_message: string | null;
}

export interface PromptRender {
  version: number;
  kind: PromptKind;
  text?: string;
  messages?: PromptMessage[];
  missing: string[];
}

export interface PromptLink {
  kind: 'eval_run' | 'app' | 'endpoint';
  ref: string;
  label: string | null;
  version: number;
  first_seen_at: string;
  last_seen_at: string;
}

export interface GenaiConfig {
  enabled: boolean;
  otlp_path: string;
  retention_days: number | null;
  traces_today: number;
  max_traces_per_day: number | null;
  platform_tracing: boolean;
  max_spans_per_trace: number;
  max_payload_chars: number;
  max_prompts: number;
  max_versions: number;
  max_template_chars: number;
  judge_max_traces: number;
  judge_default_budget_usd: number;
  judge_max_budget_usd: number;
  llm_endpoints_enabled: boolean;
}

export type TraceStatus = 'ok' | 'error' | 'unset';
export type TraceSource = 'otlp' | 'sdk' | 'platform' | 'gateway';
export const SPAN_KINDS = ['llm', 'retrieval', 'tool', 'chain', 'agent', 'embedding', 'other'] as const;
export type SpanKind = (typeof SPAN_KINDS)[number];

export interface TraceSummary {
  id: string;
  trace_id: string;
  workspace_id: string;
  name: string | null;
  source: TraceSource;
  service: string | null;
  status: TraceStatus;
  started_at: string;
  ended_at: string | null;
  duration_ms: number;
  span_count: number;
  error_count: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  input_preview: string | null;
  output_preview: string | null;
  session_id: string | null;
  user_label: string | null;
  tags: Record<string, string>;
  thumbs_up: number;
  thumbs_down: number;
  judge_score: number | null;
  expires_at: string | null;
  /** Project whose readers may see this trace (set from the app's project mapping); null = whole workspace. */
  project_id?: string | null;
}

export interface TraceSpan {
  span_id: string;
  parent_span_id: string | null;
  name: string;
  kind: SpanKind | string;
  status: TraceStatus | string;
  status_message: string | null;
  offset_ms: number;
  duration_ms: number;
  model: string | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  input: string | null;
  output: string | null;
  attributes: Record<string, unknown>;
  events: { name: string; time_ns: number; attributes: Record<string, unknown> }[];
  prompt: { prompt_id: string; name: string; version: number } | null;
}

export interface TraceFeedback {
  id: string;
  trace_id: string;
  span_id: string | null;
  source: 'human' | 'judge';
  thumb: 1 | -1 | null;
  label: string | null;
  comment: string | null;
  expected: string | null;
  score: number | null;
  reason: string | null;
  judge_name: string | null;
  judge_job_id: string | null;
  /** Set on verdicts written by an online evaluation rule. */
  online_rule_id?: string | null;
  created_by: string | null;
  created_by_name: string | null;
  created_at: string;
}

export interface TraceDetail extends TraceSummary {
  spans: TraceSpan[];
  feedback: TraceFeedback[];
}

export interface TraceList {
  items: TraceSummary[];
  total: number;
  offset: number;
  limit: number;
}

export interface TraceStatsDay {
  day: string;
  traces: number;
  errors: number;
  p50_ms: number | null;
  p95_ms: number | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  thumbs_up: number;
  thumbs_down: number;
}

export type JudgeStatus = 'queued' | 'running' | 'succeeded' | 'partial' | 'failed' | 'cancelled';

export interface JudgeJob {
  id: string;
  workspace_id: string;
  status: JudgeStatus;
  name: string | null;
  endpoint: string | null;
  rubric: string | null;
  pass_score: number | null;
  total: number;
  done: number;
  failed: number;
  budget_usd: number;
  spent_usd: number;
  error_code: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JudgeJobCreate {
  trace_ids: string[];
  endpoint: string;
  rubric: string;
  name?: string;
  pass_score?: number;
  budget_usd?: number;
}

export interface FeedbackCreate {
  thumb?: 1 | -1;
  label?: string;
  comment?: string;
  expected?: string;
  span_id?: string;
}

export interface ToEvalSet {
  trace_ids: string[];
  set_id?: string;
  name?: string;
  expected: 'feedback' | 'output' | 'none';
}

export interface ToEvalSetResult {
  set_id: string;
  set_name: string;
  added: number;
  skipped: number;
}

// ------------------------------------------------------------ settings

export interface AppProject {
  service: string;
  project_id: string;
  project_name: string | null;
}

export interface GenaiSettings {
  /** Workspace override; null means the server default. */
  retention_days: number | null;
  effective_retention_days: number;
  max_retention_days: number;
  app_projects: AppProject[];
  can_manage: boolean;
}

export const MASK_DETECTORS = ['email', 'phone', 'card', 'iban', 'id_number', 'ip_address', 'regex'] as const;
export type MaskDetector = (typeof MASK_DETECTORS)[number];

export interface MaskRule {
  id: string;
  name: string;
  detector: MaskDetector;
  pattern: string | null;
  replacement: string | null;
  service: string | null;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface MaskRuleBody {
  name: string;
  detector: MaskDetector;
  pattern?: string;
  replacement?: string;
  service?: string | null;
  enabled?: boolean;
}

export interface MaskTestBody {
  text: string;
  service?: string | null;
  rules?: MaskRuleBody[];
}

export interface MaskTestResult {
  masked: string;
  matches: { name: string; detector: MaskDetector | string; count: number }[];
  total: number;
}

// ---------------------------------------------------- online evaluation

export type OnlineKind = 'llm' | 'heuristic';
export const ONLINE_HEURISTICS = [
  'answer_present',
  'no_error',
  'latency_under_ms',
  'cost_under_usd',
  'contains',
  'not_contains',
  'matches',
] as const;
export type OnlineHeuristic = (typeof ONLINE_HEURISTICS)[number];

export interface OnlineRule {
  id: string;
  name: string;
  enabled: boolean;
  service: string | null;
  source: TraceSource | null;
  sample_rate: number;
  /** `llm`: an LLM endpoint grades the answer; `heuristic`: a rule-based check, no model call. */
  kind: OnlineKind;
  heuristic: OnlineHeuristic | null;
  heuristic_param: string | null;
  endpoint: string | null;
  rubric: string | null;
  pass_score: number;
  daily_budget_usd: number;
  spent_today_usd: number;
  alert_below: number | null;
  alert_min_samples: number;
  last_run_at: string | null;
  last_error: string | null;
  created_at: string;
  stats_24h: { samples: number; mean_score: number | null; pass_rate: number | null };
  open_alert: { id: string; opened_at: string; mean_score: number } | null;
}

export interface OnlineRuleBody {
  name: string;
  kind?: OnlineKind;
  endpoint?: string;
  rubric?: string;
  heuristic?: OnlineHeuristic;
  heuristic_param?: string | null;
  sample_rate: number;
  service?: string | null;
  source?: TraceSource | null;
  pass_score: number;
  daily_budget_usd: number;
  alert_below?: number | null;
  alert_min_samples: number;
  enabled: boolean;
}

export type SeriesBucket = 'hour' | 'day';

export interface OnlineSeries {
  bucket: SeriesBucket;
  pass_score: number;
  points: { t: string; samples: number; mean_score: number | null; pass_rate: number | null }[];
}

export interface OnlineAlert {
  id: string;
  rule_id: string;
  rule_name: string;
  status: 'open' | 'resolved';
  mean_score: number;
  threshold: number;
  samples: number;
  opened_at: string;
  resolved_at: string | null;
}

/** Filters of the trace list and the export (all optional; empty values are left out). */
export interface TraceFilters {
  q?: string;
  status?: '' | 'ok' | 'error';
  source?: '' | TraceSource;
  kind?: '' | SpanKind;
  feedback?: '' | 'up' | 'down' | 'any' | 'none' | 'judged';
  from?: string;
  to?: string;
  /** Minimum duration in milliseconds, as typed. */
  min_ms?: string;
  prompt_id?: string;
  project_id?: string;
}

/** Query parameters for a filter set: blank values dropped, search trimmed. */
export function traceParams(f: TraceFilters): Record<string, string> {
  const out: Record<string, string> = {};
  const q = (f.q ?? '').trim();
  if (q) out.q = q;
  if (f.status) out.status = f.status;
  if (f.source) out.source = f.source;
  if (f.kind) out.kind = f.kind;
  if (f.feedback) out.feedback = f.feedback;
  if (f.from) out.from = f.from;
  if (f.to) out.to = f.to;
  const ms = (f.min_ms ?? '').trim();
  if (ms !== '' && Number.isFinite(Number(ms)) && Number(ms) >= 0) out.min_ms = String(Number(ms));
  if (f.prompt_id) out.prompt_id = f.prompt_id;
  if (f.project_id) out.project_id = f.project_id;
  return out;
}

/** `a=1&b=2` for a filter set plus extra parameters (stable key order). */
export function traceQueryString(f: TraceFilters, extra: Record<string, string | number> = {}): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries({ ...traceParams(f), ...extra })) params.set(k, String(v));
  return params.toString();
}

/** Path of the export download (relative to the API base, for `fetchFile`). */
export function traceExportPath(ws: string, f: TraceFilters, format: 'jsonl' | 'csv'): string {
  return `/workspaces/${ws}/genai/traces-export?${traceQueryString(f, { format })}`;
}

export const genaiApi = {
  config: (ws: string) => api.get<GenaiConfig>(`/workspaces/${ws}/genai/config`).then((r) => r.data),

  // Prompts
  prompts: (ws: string, q?: string) =>
    api
      .get<Prompt[]>(`/workspaces/${ws}/genai/prompts`, { params: q && q.trim() ? { q: q.trim() } : {} })
      .then((r) => r.data),
  createPrompt: (ws: string, body: PromptCreate) =>
    api.post<PromptDetail>(`/workspaces/${ws}/genai/prompts`, body).then((r) => r.data),
  prompt: (id: string) => api.get<PromptDetail>(`/genai/prompts/${id}`).then((r) => r.data),
  deletePrompt: (id: string) => api.delete(`/genai/prompts/${id}`).then(() => undefined),
  createVersion: (id: string, body: PromptContent) =>
    api.post<PromptVersion>(`/genai/prompts/${id}/versions`, body).then((r) => r.data),
  version: (id: string, version: number) =>
    api.get<PromptVersion>(`/genai/prompts/${id}/versions/${version}`).then((r) => r.data),
  setAlias: (id: string, alias: string, version: number) =>
    api
      .put<{ aliases: Record<string, number> }>(`/genai/prompts/${id}/aliases/${encodeURIComponent(alias)}`, {
        version,
      })
      .then((r) => r.data),
  deleteAlias: (id: string, alias: string) =>
    api.delete(`/genai/prompts/${id}/aliases/${encodeURIComponent(alias)}`).then(() => undefined),
  diff: (id: string, from: number, to: number) =>
    api.get<PromptDiff>(`/genai/prompts/${id}/diff`, { params: { from, to } }).then((r) => r.data),
  render: (id: string, body: { version?: number; alias?: string; variables: Record<string, string> }) =>
    api.post<PromptRender>(`/genai/prompts/${id}/render`, body).then((r) => r.data),
  lineage: (id: string) =>
    api.get<{ items: PromptLink[] }>(`/genai/prompts/${id}/lineage`).then((r) => r.data.items),

  // Traces
  traces: (ws: string, filters: TraceFilters, offset = 0, limit = 50) =>
    api
      .get<TraceList>(`/workspaces/${ws}/genai/traces`, { params: { ...traceParams(filters), offset, limit } })
      .then((r) => r.data),
  stats: (ws: string, days = 7) =>
    api
      .get<{ days: TraceStatsDay[] }>(`/workspaces/${ws}/genai/traces-stats`, { params: { days } })
      .then((r) => r.data.days),
  trace: (id: string) => api.get<TraceDetail>(`/genai/traces/${id}`).then((r) => r.data),
  deleteTrace: (id: string) => api.delete(`/genai/traces/${id}`).then(() => undefined),
  addFeedback: (id: string, body: FeedbackCreate) =>
    api.post<TraceFeedback>(`/genai/traces/${id}/feedback`, body).then((r) => r.data),
  deleteFeedback: (id: string) => api.delete(`/genai/feedback/${id}`).then(() => undefined),
  toEvalSet: (ws: string, body: ToEvalSet) =>
    api.post<ToEvalSetResult>(`/workspaces/${ws}/genai/traces-to-eval-set`, body).then((r) => r.data),

  // Judges
  startJudge: (ws: string, body: JudgeJobCreate) =>
    api.post<JudgeJob>(`/workspaces/${ws}/genai/judge-jobs`, body).then((r) => r.data),
  judgeJobs: (ws: string) =>
    api.get<JudgeJob[]>(`/workspaces/${ws}/genai/judge-jobs`, { params: { limit: 10 } }).then((r) => r.data),
  judgeJob: (id: string) => api.get<JudgeJob>(`/genai/judge-jobs/${id}`).then((r) => r.data),
  cancelJudge: (id: string) => api.post<JudgeJob>(`/genai/judge-jobs/${id}/cancel`).then((r) => r.data),

  // Settings: retention, app visibility, masking
  settings: (ws: string) => api.get<GenaiSettings>(`/workspaces/${ws}/genai/settings`).then((r) => r.data),
  putSettings: (ws: string, body: { retention_days: number | null }) =>
    api.put<GenaiSettings>(`/workspaces/${ws}/genai/settings`, body).then((r) => r.data),
  putAppProject: (ws: string, body: { service: string; project_id: string | null }) =>
    api.put<{ app_projects: AppProject[] }>(`/workspaces/${ws}/genai/app-projects`, body).then((r) => r.data),
  services: (ws: string) =>
    api.get<{ services: string[] }>(`/workspaces/${ws}/genai/services`).then((r) => r.data.services),
  maskRules: (ws: string) => api.get<MaskRule[]>(`/workspaces/${ws}/genai/masking-rules`).then((r) => r.data),
  createMaskRule: (ws: string, body: MaskRuleBody) =>
    api.post<MaskRule>(`/workspaces/${ws}/genai/masking-rules`, body).then((r) => r.data),
  patchMaskRule: (id: string, body: Partial<MaskRuleBody>) =>
    api.patch<MaskRule>(`/genai/masking-rules/${id}`, body).then((r) => r.data),
  deleteMaskRule: (id: string) => api.delete(`/genai/masking-rules/${id}`).then(() => undefined),
  testMask: (ws: string, body: MaskTestBody) =>
    api.post<MaskTestResult>(`/workspaces/${ws}/genai/masking-rules/test`, body).then((r) => r.data),

  // Online evaluation
  onlineRules: (ws: string) => api.get<OnlineRule[]>(`/workspaces/${ws}/genai/online-rules`).then((r) => r.data),
  createOnlineRule: (ws: string, body: OnlineRuleBody) =>
    api.post<OnlineRule>(`/workspaces/${ws}/genai/online-rules`, body).then((r) => r.data),
  patchOnlineRule: (id: string, body: Partial<OnlineRuleBody>) =>
    api.patch<OnlineRule>(`/genai/online-rules/${id}`, body).then((r) => r.data),
  deleteOnlineRule: (id: string) => api.delete(`/genai/online-rules/${id}`).then(() => undefined),
  onlineSeries: (id: string, bucket: SeriesBucket, days = 7) =>
    api
      .get<OnlineSeries>(`/genai/online-rules/${id}/series`, { params: { days, bucket } })
      .then((r) => r.data),
  onlineAlerts: (ws: string, status: 'open' | 'resolved' | 'all' = 'open') =>
    api.get<OnlineAlert[]>(`/workspaces/${ws}/genai/online-alerts`, { params: { status } }).then((r) => r.data),
  resolveOnlineAlert: (id: string) =>
    api.post<OnlineAlert>(`/genai/online-alerts/${id}/resolve`).then((r) => r.data),
};
