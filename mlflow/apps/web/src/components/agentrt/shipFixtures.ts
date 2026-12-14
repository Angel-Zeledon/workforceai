/** Shared fixtures for the Agents page tests. */
import type { Agent, AgentCatalog, AgentRun, AgentSpec, AgentStep, AgentVersion } from '@/api/agentrt';

export const NOW = '2026-12-13T10:00:00Z';

export const LIMITS = { max_steps: 8, max_tool_calls: 10, max_write_calls: 3, timeout_s: 300, max_tokens: 60000 };

export const agent: Agent = {
  id: 'a1',
  workspace_id: 'w1',
  name: 'reviewer',
  description: 'Reviews runs',
  status: 'active',
  latest_version: 2,
  created_by: 'u1',
  created_at: NOW,
  updated_at: NOW,
  spec: { instructions: 'Review the runs', tools: ['list_runs'], limits: LIMITS },
  runs_total: 3,
  monthly_budget_usd: 10,
  month_spent_usd: 1.5,
};

export const catalog: AgentCatalog = {
  tools: [
    { name: 'list_runs', description: 'Recent runs', risk: 'read', input_schema: {}, output_schema: {}, replay_safe: true },
    { name: 'comment_on_run', description: 'Comment', risk: 'write', input_schema: {}, output_schema: {}, replay_safe: false },
    { name: 'rollback_deployment', description: 'Roll back', risk: 'destructive', input_schema: {}, output_schema: {}, replay_safe: false },
  ],
  deployment_tool_prefix: 'deployment:',
  defaults: { limits: LIMITS, approval: { write: 'approve', destructive: 'approve' } },
  families: { 'deployment:': 'read', 'rag:': 'read', 'ask_data:': 'read', 'saved_query:': 'read', 'agent:': 'write' },
  resources: {
    deployments: [{ tool: 'deployment:churn', name: 'churn', status: 'active' }],
    rag_pipelines: [{ tool: 'rag:p1', id: 'p1', name: 'handbook', status: 'ready' }],
    data_sources: [],
    saved_queries: [],
    agents: [
      { tool: 'agent:reviewer', id: 'a1', name: 'reviewer' },
      { tool: 'agent:helper', id: 'a2', name: 'helper' },
    ],
    llm_endpoints: [{ name: 'support-llm' }],
  },
};

export function version(n: number, spec: Partial<AgentSpec> = {}): AgentVersion {
  return {
    id: `v${n}`,
    version: n,
    spec: { instructions: `v${n}`, tools: [], ...spec },
    spec_hash: 'abcdef0123456789',
    note: `note ${n}`,
    created_by: 'u1',
    created_at: NOW,
  };
}

export function run(over: Partial<AgentRun> = {}): AgentRun {
  return {
    id: 'r9',
    workspace_id: 'w1',
    agent_id: 'a1',
    agent_name: 'reviewer',
    version: 2,
    status: 'queued',
    input: 'check',
    output: null,
    error_code: null,
    error_params: null,
    initiated_by: 'u1',
    trigger: { kind: 'manual' },
    trace_id: 't'.repeat(32),
    steps: 0,
    tool_calls: 0,
    write_calls: 0,
    tokens_in: 0,
    tokens_out: 0,
    cost_micro: 0,
    cancel_requested: false,
    started_at: NOW,
    finished_at: null,
    created_at: NOW,
    ...over,
  };
}

export function step(over: Partial<AgentStep> = {}): AgentStep {
  return {
    id: `s${over.seq ?? 1}`,
    seq: 1,
    kind: 'llm',
    status: 'ok',
    tool: null,
    risk: null,
    input: null,
    output: null,
    error_code: null,
    span_id: 'abcdabcdabcdabcd',
    started_at: NOW,
    ended_at: NOW,
    latency_ms: 12,
    tokens_in: 100,
    tokens_out: 20,
    ...over,
  };
}

/** An axios-like error carrying a coded API answer. */
export function apiError(status: number, code: string, params: Record<string, unknown> = {}) {
  return Object.assign(new Error(code), { response: { status, data: { detail: code, code, params } } });
}
