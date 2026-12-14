/** AI agents (agent runtime): versioned specs, tool catalogue, runs, steps and approvals. */

import { api } from '@/api/client';

export type ToolRisk = 'read' | 'write' | 'destructive';
export type WriteMode = 'auto' | 'approve' | 'deny';
export type AgentRunStatus = 'queued' | 'running' | 'waiting_approval' | 'succeeded' | 'failed' | 'cancelled';
export type AgentStepStatus =
  | 'planned'
  | 'awaiting_approval'
  | 'approved'
  | 'running'
  | 'ok'
  | 'error'
  | 'denied'
  | 'rejected';

export interface AgentLimits {
  max_steps: number;
  max_tool_calls: number;
  max_write_calls: number;
  timeout_s: number;
  max_tokens: number;
}

export interface AgentSpec {
  instructions: string;
  model?: { backend: 'workspace' };
  tools: string[];
  limits?: Partial<AgentLimits>;
  approval?: { write?: WriteMode; destructive?: 'approve' | 'deny'; overrides?: Record<string, WriteMode> };
  deny?: string[];
  output_schema?: Record<string, unknown> | null;
}

export interface CatalogTool {
  name: string;
  description: string;
  risk: ToolRisk;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
  replay_safe: boolean;
}

export interface AgentCatalog {
  tools: CatalogTool[];
  deployment_tool_prefix: string;
  defaults: { limits: AgentLimits; approval: { write: WriteMode; destructive: 'approve' | 'deny' } };
}

export interface Agent {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  status: 'active' | 'archived';
  latest_version: number;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  spec: (AgentSpec & { limits: AgentLimits }) | null;
  runs_total: number;
}

export interface AgentRun {
  id: string;
  workspace_id: string;
  agent_id: string;
  agent_name: string | null;
  version: number;
  status: AgentRunStatus;
  input: unknown;
  output: { answer?: unknown } | null;
  error_code: string | null;
  error_params: Record<string, unknown> | null;
  initiated_by: string | null;
  trigger: Record<string, unknown> | null;
  trace_id: string;
  steps: number;
  tool_calls: number;
  write_calls: number;
  tokens_in: number;
  tokens_out: number;
  cost_micro: number;
  cancel_requested: boolean;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface AgentStep {
  id: string;
  seq: number;
  kind: 'llm' | 'tool';
  status: AgentStepStatus;
  tool: string | null;
  risk: ToolRisk | null;
  input: unknown;
  output: unknown;
  error_code: string | null;
  span_id: string;
  started_at: string;
  ended_at: string | null;
  latency_ms: number | null;
  tokens_in: number;
  tokens_out: number;
}

export interface AgentApproval {
  id: string;
  run_id: string;
  agent_id: string | null;
  agent_name: string | null;
  tool: string;
  risk: ToolRisk;
  arguments: unknown;
  summary: string | null;
  state: 'pending' | 'approved' | 'rejected' | 'cancelled';
  requested_by: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_reason: string | null;
  created_at: string;
  can_decide: boolean;
}

export const ACTIVE_RUN: readonly AgentRunStatus[] = ['queued', 'running'];

const W = (ws: string) => `/workspaces/${ws}`;

export const agentApi = {
  catalog: (ws: string) => api.get<AgentCatalog>(`${W(ws)}/agent-catalog`).then((r) => r.data),
  agents: (ws: string) => api.get<Agent[]>(`${W(ws)}/agents`).then((r) => r.data),
  agent: (ws: string, id: string) => api.get<Agent>(`${W(ws)}/agents/${id}`).then((r) => r.data),
  create: (ws: string, body: { name: string; description?: string; spec: AgentSpec }) =>
    api.post<Agent>(`${W(ws)}/agents`, body).then((r) => r.data),
  start: (ws: string, id: string, input: unknown) =>
    api.post<AgentRun>(`${W(ws)}/agents/${id}/runs`, { input }).then((r) => r.data),
  runs: (ws: string, agentId?: string) =>
    api.get<AgentRun[]>(`${W(ws)}/agent-runs`, { params: agentId ? { agent_id: agentId } : {} }).then((r) => r.data),
  run: (ws: string, id: string) => api.get<AgentRun>(`${W(ws)}/agent-runs/${id}`).then((r) => r.data),
  steps: (ws: string, id: string) => api.get<AgentStep[]>(`${W(ws)}/agent-runs/${id}/steps`).then((r) => r.data),
  cancel: (ws: string, id: string) => api.post<AgentRun>(`${W(ws)}/agent-runs/${id}/cancel`).then((r) => r.data),
  approvals: (ws: string) => api.get<AgentApproval[]>(`${W(ws)}/agent-approvals`).then((r) => r.data),
  decide: (ws: string, id: string, approve: boolean, reason?: string) =>
    api
      .post<AgentApproval>(`${W(ws)}/agent-approvals/${id}/decision`, { approve, reason: reason || undefined })
      .then((r) => r.data),
};
