/** LLM evaluation (test sets, runs, comparison) and live quality monitoring of endpoints. */

import { api } from '@/api/client';

export interface EvalLimits {
  max_sets: number;
  max_rows: number;
  max_input_chars: number;
  max_expected_chars: number;
  max_candidates: number;
  max_runs_per_day: number;
  max_active_runs: number;
  default_budget_usd: number;
  max_budget_usd: number;
  max_tokens: number;
  check_types: string[];
}

export interface EvalSet {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  row_count: number;
  created_at: string;
  updated_at: string;
}

export interface EvalRow {
  id: string;
  position: number;
  input: string;
  expected: string | null;
}

export interface EvalCheck {
  type: 'exact' | 'contains' | 'regex' | 'json_valid' | 'json_schema' | 'numeric';
  ignore_case?: boolean;
  value?: string;
  pattern?: string;
  schema?: Record<string, unknown>;
  abs_tol?: number;
  rel_tol?: number;
}

export interface EvalJudge {
  endpoint: string;
  rubric: string;
  pass_score: number;
}

export interface EvalSummary {
  rows: number;
  answered: number;
  errors: number;
  not_run: number;
  checked: number;
  passed: number;
  pass_rate: number | null;
  judge: { judged: number; invalid: number; mean_score: number; pass_rate: number | null } | null;
  latency_ms: { mean: number; p50: number; p95: number } | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  cost_per_row_usd: number | null;
  stopped_by_budget: boolean;
  run_cap_hit: boolean;
}

export interface EvalCandidate {
  id: string;
  position: number;
  label: string;
  endpoint: string;
  model: string;
  system_prompt: string | null;
  status: string;
  rows_done: number;
  error_code: string | null;
  summary: EvalSummary | null;
}

export interface EvalRun {
  id: string;
  set_id: string | null;
  set_name: string;
  status: 'queued' | 'running' | 'succeeded' | 'partial' | 'failed' | 'cancelled';
  rows_planned: number;
  budget_usd: number;
  spent_usd: number;
  error_code: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  candidates: EvalCandidate[];
  checks?: EvalCheck[];
  judge?: EvalJudge | null;
}

export interface EvalResult {
  row_id: string | null;
  position: number;
  status: 'ok' | 'error' | 'not_run';
  answer: string | null;
  checks: { type: string; passed: boolean | null; score: number | null; detail: string | null }[];
  passed: boolean | null;
  judge_score: number | null;
  judge_reason: string | null;
  judge_error: string | null;
  error_code: string | null;
  latency_ms: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
}

export interface EvalCompare {
  candidates: EvalCandidate[];
  total: number;
  rows: {
    row_id: string;
    position: number;
    input: string;
    expected: string | null;
    results: Record<string, EvalResult | null>;
  }[];
}

export interface RunBody {
  candidates: { endpoint: string; label?: string; system_prompt?: string }[];
  checks: EvalCheck[];
  judge?: EvalJudge | null;
  budget_usd?: number;
  max_tokens?: number;
}

export interface MonitorDay {
  day: string;
  calls: number;
  errors: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  empty_rate: number | null;
  refusal_rate: number | null;
  schema_fail_rate: number | null;
}

export interface MonitorSettings {
  json_schema: Record<string, unknown> | null;
  sample_rate: number;
  sample_retention_days: number;
  error_pct: number | null;
  p95_ms: number | null;
  refusal_pct: number | null;
  empty_pct: number | null;
  schema_fail_pct: number | null;
  min_calls: number;
  max_sample_rate: number;
  max_retention_days: number;
  max_samples: number;
}

export interface MonitorSeries {
  days: number;
  daily: MonitorDay[];
  totals: {
    calls: number;
    errors: number;
    error_rate: number | null;
    cost_usd: number;
    empty_rate: number | null;
    refusal_rate: number | null;
    schema_fail_rate: number | null;
    inspected_calls: number;
    p50_latency_ms: number | null;
    p95_latency_ms: number | null;
  };
  settings: MonitorSettings;
}

export interface LlmAlert {
  id: string;
  endpoint_id: string;
  endpoint: string;
  day: string;
  kind: string;
  value: number;
  threshold: number;
  calls: number;
  status: 'open' | 'acknowledged';
  created_at: string;
}

export interface MonitorSample {
  id: string;
  request_id: string;
  created_at: string;
  expires_at: string;
  prompt: string;
  answer: string;
  flags: string[];
}

export const evalApi = {
  limits: (ws: string) =>
    api.get<EvalLimits>(`/workspaces/${ws}/llm-eval/config`).then((r) => r.data),
  sets: (ws: string) => api.get<EvalSet[]>(`/workspaces/${ws}/llm-eval/sets`).then((r) => r.data),
  createSet: (ws: string, body: { name: string; description?: string }) =>
    api.post<EvalSet>(`/workspaces/${ws}/llm-eval/sets`, body).then((r) => r.data),
  deleteSet: (id: string) => api.delete(`/llm-eval/sets/${id}`).then(() => undefined),
  rows: (id: string) => api.get<EvalRow[]>(`/llm-eval/sets/${id}/rows`).then((r) => r.data),
  putRows: (id: string, body: { rows?: { input: string; expected?: string | null }[]; csv?: string }) =>
    api.put<EvalSet>(`/llm-eval/sets/${id}/rows`, body).then((r) => r.data),
  runs: (ws: string, set_id?: string) =>
    api
      .get<EvalRun[]>(`/workspaces/${ws}/llm-eval/runs`, { params: set_id ? { set_id } : {} })
      .then((r) => r.data),
  startRun: (set_id: string, body: RunBody) =>
    api.post<EvalRun>(`/llm-eval/sets/${set_id}/runs`, body).then((r) => r.data),
  run: (id: string) => api.get<EvalRun>(`/llm-eval/runs/${id}`).then((r) => r.data),
  cancelRun: (id: string) => api.post<EvalRun>(`/llm-eval/runs/${id}/cancel`).then((r) => r.data),
  deleteRun: (id: string) => api.delete(`/llm-eval/runs/${id}`).then(() => undefined),
  compare: (id: string, only_differences: boolean, offset = 0) =>
    api
      .get<EvalCompare>(`/llm-eval/runs/${id}/compare`, {
        params: { only_differences, offset, limit: 25 },
      })
      .then((r) => r.data),
  monitor: (endpoint_id: string, days = 14) =>
    api
      .get<MonitorSeries>(`/llm-endpoints/${endpoint_id}/monitor`, { params: { days } })
      .then((r) => r.data),
  putSettings: (endpoint_id: string, body: Record<string, unknown>) =>
    api
      .put<MonitorSettings>(`/llm-endpoints/${endpoint_id}/monitor/settings`, body)
      .then((r) => r.data),
  samples: (endpoint_id: string) =>
    api.get<MonitorSample[]>(`/llm-endpoints/${endpoint_id}/monitor/samples`).then((r) => r.data),
  deleteSamples: (endpoint_id: string) =>
    api.delete(`/llm-endpoints/${endpoint_id}/monitor/samples`).then(() => undefined),
  alerts: (ws: string, endpoint_id?: string) =>
    api
      .get<LlmAlert[]>(`/workspaces/${ws}/llm-alerts`, {
        params: endpoint_id ? { endpoint_id } : {},
      })
      .then((r) => r.data),
  ackAlert: (id: string) => api.post<LlmAlert>(`/llm-alerts/${id}/acknowledge`).then((r) => r.data),
};
