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

export type AgentModel = { backend: 'workspace' } | { backend: 'endpoint'; alias: string };

export interface AgentMemorySpec {
  thread_messages?: number;
  long_term?: boolean;
  recall_k?: number;
  retention_days?: number;
}

export interface AgentRagSpec {
  pipelines: string[];
  top_k?: number;
}

export type GuardrailAction = 'off' | 'flag' | 'mask' | 'block';
export const PII_KINDS = ['email', 'phone', 'card', 'iban', 'ssn', 'ip', 'id_es', 'secret'] as const;
export type PiiKind = (typeof PII_KINDS)[number];
export const GUARDRAIL_RULES_INPUT = ['pii', 'toxicity', 'jailbreak'] as const;
export const GUARDRAIL_RULES_OUTPUT = ['pii', 'toxicity', 'json_schema'] as const;
export type GuardrailRule = 'pii' | 'toxicity' | 'jailbreak' | 'json_schema';
/** Actions each guardrail rule accepts (server `ragops.guardrails._ACTIONS`). */
export const GUARDRAIL_ACTIONS: Record<GuardrailRule, readonly GuardrailAction[]> = {
  pii: ['off', 'flag', 'mask', 'block'],
  toxicity: ['off', 'flag', 'block'],
  jailbreak: ['off', 'flag', 'block'],
  json_schema: ['off', 'flag', 'block'],
};

export interface GuardrailRuleConfig {
  action?: GuardrailAction;
  kinds?: PiiKind[];
  threshold?: number;
  schema?: Record<string, unknown> | null;
}

export interface AgentGuardrails {
  input?: Partial<Record<'pii' | 'toxicity' | 'jailbreak', GuardrailRuleConfig>>;
  output?: Partial<Record<'pii' | 'toxicity' | 'json_schema', GuardrailRuleConfig>>;
  llm_judge?: { endpoint?: string | null; rules?: string[]; band?: [number, number] };
}

export interface AgentSpec {
  instructions: string;
  model?: AgentModel;
  tools: string[];
  limits?: Partial<AgentLimits>;
  approval?: { write?: WriteMode; destructive?: 'approve' | 'deny'; overrides?: Record<string, WriteMode> };
  deny?: string[];
  output_schema?: Record<string, unknown> | null;
  /** Whose rights tools run with: the person (or trigger owner) who starts the run, or the agent's own identity. */
  run_as?: 'initiator' | 'agent';
  memory?: AgentMemorySpec;
  rag?: AgentRagSpec;
  guardrails?: AgentGuardrails;
  budget?: { max_cost_usd?: number };
}

export interface CatalogTool {
  name: string;
  description: string;
  risk: ToolRisk;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
  replay_safe: boolean;
}

export interface CatalogResource {
  /** Tool name to put in the spec (`deployment:churn`); absent for LLM endpoints. */
  tool?: string;
  id?: string;
  name: string;
  status?: string;
}

export interface CatalogResources {
  deployments: CatalogResource[];
  rag_pipelines: CatalogResource[];
  data_sources: CatalogResource[];
  saved_queries: CatalogResource[];
  agents: CatalogResource[];
  llm_endpoints: CatalogResource[];
}

export interface AgentCatalog {
  tools: CatalogTool[];
  deployment_tool_prefix: string;
  defaults: { limits: AgentLimits; approval: { write: WriteMode; destructive: 'approve' | 'deny' } };
  /** Typed tool families: prefix -> risk class. Absent on older servers. */
  families?: Record<string, ToolRisk>;
  resources?: CatalogResources;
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
  /** Spend cap per UTC month (USD); null = none. Absent on older servers. */
  monthly_budget_usd?: number | null;
  month_spent_usd?: number;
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
  thread_id?: string | null;
  publication_id?: string | null;
  eval_run_id?: string | null;
  parent_run_id?: string | null;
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


export interface AgentVersion {
  id: string;
  version: number;
  spec: AgentSpec;
  spec_hash: string;
  note: string | null;
  created_by: string | null;
  created_at: string;
}

export interface AgentTrace {
  trace_id: string;
  spans: Record<string, unknown>[];
}

export type TriggerKind = 'schedule' | 'webhook' | 'event';

export interface TriggerConfig {
  cron?: string;
  interval_seconds?: number;
  events?: string[];
  /** Event triggers: only events about this agent. */
  agent_id?: string;
}

export interface AgentTrigger {
  id: string;
  agent_id: string;
  kind: TriggerKind;
  config: TriggerConfig | null;
  input: unknown;
  version: number | null;
  enabled: boolean;
  min_interval_seconds: number;
  secret_prefix: string | null;
  hook_path: string | null;
  last_fired_at: string | null;
  last_status: string | null;
  last_error: string | null;
  last_run_id: string | null;
  created_by: string | null;
  created_at: string;
  /** Webhook secret: only in the answer to create / rotate, never again. */
  secret?: string;
}

export interface TriggerBody {
  kind?: TriggerKind;
  config?: TriggerConfig | null;
  input?: unknown;
  version?: number | null;
  enabled?: boolean;
  min_interval_seconds?: number;
}

export interface TriggerFireResult {
  status: 'started' | 'disabled' | 'debounced' | 'limited' | 'failed' | string;
  run_id?: string;
  error?: string;
}

export interface GateResult {
  version: number;
  passed: boolean;
  reason: 'no_gate' | 'gate_set_missing' | 'not_evaluated' | 'below_threshold' | 'regression' | 'passed' | string;
  checked_at?: string;
  eval_run_id?: string;
  score?: number | null;
  threshold?: number | null;
  previous_score?: number | null;
}

export interface AgentPublication {
  id: string;
  agent_id: string;
  agent_name: string | null;
  alias: string;
  version: number;
  enabled: boolean;
  chat_page: boolean;
  mcp: boolean;
  allowed_origins: string[];
  public_daily_cap: number | null;
  embed_prefix: string | null;
  has_embed_token: boolean;
  gate_eval_set_id: string | null;
  gate_min_score: number | null;
  last_gate: GateResult | null;
  /** Path of the OpenAI-compatible base URL (`/llm/v1/agents/<alias>`). */
  openai_base_url: string;
  openai_model: string;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  /** Chat-page token: only in the answer that created it, never again. */
  embed_token?: string;
}

export interface PublicationBody {
  alias?: string;
  version?: number | null;
  enabled?: boolean;
  chat_page?: boolean;
  mcp?: boolean;
  allowed_origins?: string[] | null;
  public_daily_cap?: number | null;
  gate_eval_set_id?: string | null;
  gate_min_score?: number | null;
}

export interface AgentThread {
  id: string;
  key: string;
  title: string | null;
  messages: number;
  last_message_at: string | null;
  created_at: string;
}

export interface AgentMessage {
  seq: number;
  role: string;
  content: unknown;
  run_id: string | null;
  created_at: string;
}

export interface AgentMemoryItem {
  id: string;
  scope: string;
  text: string;
  run_id: string | null;
  created_by: string | null;
  created_at: string;
  expires_at: string | null;
  score?: number;
}

export type EvalCheckType = 'exact' | 'contains' | 'regex' | 'json_valid' | 'json_schema' | 'numeric';
export const EVAL_CHECK_TYPES: readonly EvalCheckType[] = ['exact', 'contains', 'regex', 'json_valid', 'json_schema', 'numeric'];

export interface EvalCheck {
  type: EvalCheckType;
  ignore_case?: boolean;
  value?: string;
  pattern?: string;
  schema?: Record<string, unknown>;
  abs_tol?: number;
  rel_tol?: number;
}

export interface EvalCase {
  input: unknown;
  expected?: string;
  checks?: EvalCheck[];
  rubric?: string;
  required_tools?: string[];
  forbidden_tools?: string[];
  max_steps?: number;
}

export interface EvalSet {
  id: string;
  agent_id: string;
  name: string;
  description: string | null;
  cases: EvalCase[];
  pass_threshold: number;
  judge_endpoint: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface EvalSetBody {
  name?: string;
  description?: string | null;
  cases?: EvalCase[];
  pass_threshold?: number;
  judge_endpoint?: string | null;
}

export interface EvalCheckResult {
  type: string;
  passed: boolean;
  detail?: string | null;
  tool?: string;
  score?: number;
}

export interface EvalTaskResult {
  index: number;
  run_id?: string;
  status: string;
  checks: EvalCheckResult[];
  tools?: string[];
  score: number;
  passed: boolean;
  steps?: number;
  cost_micro?: number;
}

export type EvalRunStatus = 'running' | 'scoring' | 'passed' | 'failed' | 'error';

export interface EvalRun {
  id: string;
  agent_id: string;
  eval_set_id: string;
  version: number;
  status: EvalRunStatus;
  threshold: number;
  score: number | null;
  passed_cases: number | null;
  total_cases: number;
  results: EvalTaskResult[];
  cost_usd: number;
  error_code: string | null;
  created_by: string | null;
  created_at: string;
  finished_at: string | null;
}

export type IdentityRole = 'service_account' | 'viewer' | 'member';
export type IdentityScope = 'read' | 'predict' | 'write';

export interface AgentIdentity {
  user_id: string;
  role: IdentityRole;
  scopes: IdentityScope[];
  api_key_id: string | null;
  created_at: string;
  created_by: string | null;
}

export interface AgentCostItem {
  agent_id: string;
  name: string;
  status: string;
  runs: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  tool_calls: number;
  month_spent_usd: number;
  monthly_budget_usd: number | null;
  /** Share of the monthly budget used (0..1+); null without a budget. */
  budget_used: number | null;
}

export interface AgentCosts {
  days: number;
  since: string;
  total_usd: number;
  items: AgentCostItem[];
}

export interface PublicAgentInfo {
  alias: string;
  name: string;
  description: string | null;
}

export interface PublicChatAnswer {
  status: AgentRunStatus;
  content: string;
  run_id: string | null;
}

/** Final run states (no more steps will come). */
export const FINAL_RUN: readonly AgentRunStatus[] = ['succeeded', 'failed', 'cancelled'];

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
  /** Start a run of a pinned version and/or inside a conversation thread (playground). */
  startWith: (ws: string, id: string, body: { input: unknown; version?: number; thread?: string }) =>
    api.post<AgentRun>(`${W(ws)}/agents/${id}/runs`, body).then((r) => r.data),
  patch: (
    ws: string,
    id: string,
    body: { description?: string; status?: 'active' | 'archived'; monthly_budget_usd?: number },
  ) => api.patch<Agent>(`${W(ws)}/agents/${id}`, body).then((r) => r.data),
  agentsAll: (ws: string) =>
    api.get<Agent[]>(`${W(ws)}/agents`, { params: { include_archived: true } }).then((r) => r.data),
  versions: (ws: string, id: string) =>
    api.get<AgentVersion[]>(`${W(ws)}/agents/${id}/versions`).then((r) => r.data),
  createVersion: (ws: string, id: string, body: { spec: AgentSpec; note?: string }) =>
    api.post<AgentVersion>(`${W(ws)}/agents/${id}/versions`, body).then((r) => r.data),
  runs: (ws: string, agentId?: string) =>
    api.get<AgentRun[]>(`${W(ws)}/agent-runs`, { params: agentId ? { agent_id: agentId } : {} }).then((r) => r.data),
  run: (ws: string, id: string) => api.get<AgentRun>(`${W(ws)}/agent-runs/${id}`).then((r) => r.data),
  steps: (ws: string, id: string) => api.get<AgentStep[]>(`${W(ws)}/agent-runs/${id}/steps`).then((r) => r.data),
  /** Steps after `afterSeq` (poll with the last seq seen). */
  stepsAfter: (ws: string, id: string, afterSeq: number) =>
    api
      .get<AgentStep[]>(`${W(ws)}/agent-runs/${id}/steps`, { params: { after_seq: afterSeq } })
      .then((r) => r.data),
  trace: (ws: string, id: string) => api.get<AgentTrace>(`${W(ws)}/agent-runs/${id}/trace`).then((r) => r.data),
  runsOf: (ws: string, agentId: string, limit = 100) =>
    api.get<AgentRun[]>(`${W(ws)}/agent-runs`, { params: { agent_id: agentId, limit } }).then((r) => r.data),
  cancel: (ws: string, id: string) => api.post<AgentRun>(`${W(ws)}/agent-runs/${id}/cancel`).then((r) => r.data),
  approvals: (ws: string) => api.get<AgentApproval[]>(`${W(ws)}/agent-approvals`).then((r) => r.data),
  decide: (ws: string, id: string, approve: boolean, reason?: string) =>
    api
      .post<AgentApproval>(`${W(ws)}/agent-approvals/${id}/decision`, { approve, reason: reason || undefined })
      .then((r) => r.data),
};

/** agents-ship: triggers, publications, memory, evaluations, identity and costs. */
export const agentShipApi = {
  triggers: (ws: string, agentId: string) =>
    api.get<AgentTrigger[]>(`${W(ws)}/agents/${agentId}/triggers`).then((r) => r.data),
  createTrigger: (ws: string, agentId: string, body: TriggerBody) =>
    api.post<AgentTrigger>(`${W(ws)}/agents/${agentId}/triggers`, body).then((r) => r.data),
  patchTrigger: (ws: string, id: string, body: TriggerBody) =>
    api.patch<AgentTrigger>(`${W(ws)}/agent-triggers/${id}`, body).then((r) => r.data),
  deleteTrigger: (ws: string, id: string) => api.delete(`${W(ws)}/agent-triggers/${id}`).then(() => undefined),
  fireTrigger: (ws: string, id: string) =>
    api.post<TriggerFireResult>(`${W(ws)}/agent-triggers/${id}/fire`).then((r) => r.data),
  rotateTriggerSecret: (ws: string, id: string) =>
    api.post<AgentTrigger>(`${W(ws)}/agent-triggers/${id}/rotate-secret`).then((r) => r.data),
  triggerEvents: (ws: string) =>
    api.get<{ events: string[] }>(`${W(ws)}/agent-trigger-events`).then((r) => r.data.events),

  publications: (ws: string, agentId?: string) =>
    api
      .get<AgentPublication[]>(`${W(ws)}/agent-publications`, { params: agentId ? { agent_id: agentId } : {} })
      .then((r) => r.data),
  createPublication: (ws: string, agentId: string, body: PublicationBody) =>
    api.post<AgentPublication>(`${W(ws)}/agents/${agentId}/publications`, body).then((r) => r.data),
  patchPublication: (ws: string, id: string, body: PublicationBody) =>
    api.patch<AgentPublication>(`${W(ws)}/agent-publications/${id}`, body).then((r) => r.data),
  deletePublication: (ws: string, id: string) =>
    api.delete(`${W(ws)}/agent-publications/${id}`).then(() => undefined),
  gate: (ws: string, id: string, version: number) =>
    api.get<GateResult>(`${W(ws)}/agent-publications/${id}/gate`, { params: { version } }).then((r) => r.data),
  newEmbedToken: (ws: string, id: string) =>
    api.post<AgentPublication>(`${W(ws)}/agent-publications/${id}/embed-token`).then((r) => r.data),
  chat: (ws: string, alias: string, body: { message: string; thread?: string; wait_seconds?: number }) =>
    api
      .post<{ status: AgentRunStatus; content: string; run_id: string | null; error_code: string | null; thread: string | null; alias: string }>(
        `${W(ws)}/agent-chat/${encodeURIComponent(alias)}`,
        body,
      )
      .then((r) => r.data),

  threads: (ws: string, agentId: string) =>
    api.get<AgentThread[]>(`${W(ws)}/agents/${agentId}/threads`).then((r) => r.data),
  messages: (ws: string, threadId: string) =>
    api.get<AgentMessage[]>(`${W(ws)}/agent-threads/${threadId}/messages`).then((r) => r.data),
  deleteThread: (ws: string, threadId: string) =>
    api.delete(`${W(ws)}/agent-threads/${threadId}`).then(() => undefined),
  memories: (ws: string, agentId: string, q?: string) =>
    api
      .get<AgentMemoryItem[]>(`${W(ws)}/agents/${agentId}/memories`, { params: q && q.trim() ? { q: q.trim() } : {} })
      .then((r) => r.data),
  addMemory: (ws: string, agentId: string, body: { text: string; retention_days?: number }) =>
    api.post<AgentMemoryItem>(`${W(ws)}/agents/${agentId}/memories`, body).then((r) => r.data),
  deleteMemory: (ws: string, id: string) => api.delete(`${W(ws)}/agent-memories/${id}`).then(() => undefined),

  evalSets: (ws: string, agentId: string) =>
    api.get<EvalSet[]>(`${W(ws)}/agents/${agentId}/eval-sets`).then((r) => r.data),
  createEvalSet: (ws: string, agentId: string, body: EvalSetBody) =>
    api.post<EvalSet>(`${W(ws)}/agents/${agentId}/eval-sets`, body).then((r) => r.data),
  patchEvalSet: (ws: string, id: string, body: EvalSetBody) =>
    api.patch<EvalSet>(`${W(ws)}/agent-eval-sets/${id}`, body).then((r) => r.data),
  deleteEvalSet: (ws: string, id: string) => api.delete(`${W(ws)}/agent-eval-sets/${id}`).then(() => undefined),
  startEval: (ws: string, setId: string, version?: number) =>
    api.post<EvalRun>(`${W(ws)}/agent-eval-sets/${setId}/runs`, { version }).then((r) => r.data),
  evalRuns: (ws: string, agentId: string) =>
    api.get<EvalRun[]>(`${W(ws)}/agents/${agentId}/eval-runs`).then((r) => r.data),
  evalRun: (ws: string, id: string) => api.get<EvalRun>(`${W(ws)}/agent-eval-runs/${id}`).then((r) => r.data),

  identity: (ws: string, agentId: string) =>
    api
      .get<{ identity: AgentIdentity | null }>(`${W(ws)}/agents/${agentId}/identity`)
      .then((r) => r.data.identity),
  putIdentity: (ws: string, agentId: string, body: { role: IdentityRole; scopes: IdentityScope[] }) =>
    api
      .put<{ identity: AgentIdentity | null }>(`${W(ws)}/agents/${agentId}/identity`, body)
      .then((r) => r.data.identity),
  deleteIdentity: (ws: string, agentId: string) =>
    api.delete(`${W(ws)}/agents/${agentId}/identity`).then(() => undefined),

  costs: (ws: string, days: number) =>
    api.get<AgentCosts>(`${W(ws)}/agent-costs`, { params: { days } }).then((r) => r.data),
};

/** The hosted chat page (`/a/:token`): no sign-in, the token is the credential. */
export const publicAgentApi = {
  info: (token: string) =>
    api.get<PublicAgentInfo>(`/public/agents/${encodeURIComponent(token)}`).then((r) => r.data),
  chat: (token: string, body: { message: string; session?: string }) =>
    api
      .post<PublicChatAnswer>(`/public/agents/${encodeURIComponent(token)}/chat`, body, { timeout: 120_000 })
      .then((r) => r.data),
};
