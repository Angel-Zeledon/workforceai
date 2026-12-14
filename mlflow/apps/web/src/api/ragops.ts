/** RAG pipelines, gateway guardrails, conversation and agent evaluation, and the prompt playground. */
import { api } from '@/api/client';

// ---------------------------------------------------------------- policies

export type ChunkStrategy = 'paragraph' | 'sentence' | 'fixed' | 'markdown' | 'recursive' | 'semantic';
export type RerankKind = 'none' | 'lexical' | 'mmr' | 'endpoint' | 'cross_encoder';
export interface RerankPolicy {
  kind: RerankKind;
  endpoint: string | null;
  model: string | null;
  top_n: number;
}
export type EmbeddingKind = 'none' | 'hashing' | 'texts' | 'endpoint';
export type IndexBackend = 'auto' | 'pgvector' | 'hnswlib' | 'exact';
export type RetrievalMode = 'hybrid' | 'dense' | 'keyword';

export interface RagConfig {
  chunking: { strategy: ChunkStrategy; size: number; overlap: number };
  embedding: { kind: EmbeddingKind; endpoint: string | null; dim: number | null };
  index: { backend: IndexBackend };
  retrieval: { mode: RetrievalMode; top_k: number; min_score: number | null; rerank?: RerankPolicy };
  generation: {
    endpoint: string | null;
    prompt: string | null;
    system: string | null;
    max_context_chars: number;
    max_tokens: number;
  };
}

export interface RagCaps {
  pipelines: number;
  documents_per_pipeline: number;
  chunks_per_pipeline: number;
  eval_items: number;
  sim_turns: number;
  sim_scenarios: number;
  judge_sessions: number;
  active_runs: number;
  judge_budget_usd: number;
}

export interface RagSummary {
  enabled: boolean;
  llm_endpoints_enabled: boolean;
  caps: RagCaps;
  index_backends: {
    pgvector: boolean;
    pgvector_installed: boolean;
    postgres: boolean;
    hnswlib: boolean;
    exact: boolean;
    configured: string;
  };
  embedding_kinds: Record<EmbeddingKind, boolean>;
  chunk_strategies: ChunkStrategy[];
  retrieval_modes: RetrievalMode[];
  rerank_kinds?: RerankKind[];
  document_kinds?: string[];
  default_pipeline?: { id: string; name: string } | null;
  defaults: RagConfig;
  judges: { answer: Record<string, unknown> | string[]; session: Record<string, unknown> | string[] };
  llm_available: boolean;
  can_write: boolean;
}

export type PipelineStatus = 'empty' | 'ready' | 'stale' | 'building' | 'error' | string;

export interface RagPipeline {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  status: PipelineStatus;
  config: RagConfig;
  index: {
    backend: string | null;
    version: number;
    built_at: string | null;
    embed_model: string | null;
    dim: number | null;
    documents: number;
    chunks: number;
  };
  deployed: boolean;
  serve_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface RagDoc {
  id: string;
  name: string;
  kind: string;
  source: string;
  chars: number;
  chunk_count: number;
  created_at: string;
  meta?: Record<string, unknown>;
}

export interface RagPassage {
  chunk_id: string;
  document: string;
  document_id?: string;
  page?: number | null;
  score: number;
  text: string;
  lexical_rank?: number | null;
  dense_rank?: number | null;
}

export interface RagQueryResult {
  passages: RagPassage[];
  backend: string;
  mode: string;
  took_ms: number;
  rerank?: { kind: RerankKind; applied: boolean; used?: RerankKind; fallback?: string } | null;
  filtered_chunks?: number | null;
}

// ----------------------------------------------------------------- sources

export type SourceKind = 's3' | 'gcs' | 'azure_blob' | 'web' | 'sitemap' | 'rest';
export type SourceStatus = 'idle' | 'queued' | 'running' | 'ok' | 'partial' | 'failed';

export interface SourceRunError {
  id: string;
  code: string;
}
export interface SourceRun {
  id: string;
  trigger: 'manual' | 'schedule';
  status: SourceStatus;
  seen: number;
  added: number;
  updated: number;
  unchanged: number;
  removed: number;
  failed: number;
  errors: SourceRunError[];
  error_code: string | null;
  note: string | null;
  started_at: string;
  finished_at: string | null;
}
export interface RagSourceRow {
  id: string;
  pipeline_id: string;
  name: string;
  kind: SourceKind;
  config: Record<string, unknown>;
  connection_id: string | null;
  secret_id: string | null;
  enabled: boolean;
  schedule_minutes: number | null;
  status: SourceStatus;
  last_error: string | null;
  last_sync_at: string | null;
  next_sync_at: string | null;
  created_at: string;
  runs?: SourceRun[];
}
export interface SourceKinds {
  kinds: SourceKind[];
  rest_presets: Record<string, { label: string; config: Record<string, unknown>; secret: string }>;
  connections: { id: string; name: string; kind: string }[];
  secrets: { id: string; name: string; kind: string }[];
  limits: { items_per_sync: number; max_item_mb: number; max_depth: number; min_schedule_minutes: number; sync_seconds: number };
  file_extensions: string[];
}
export interface SourceBody {
  name: string;
  kind: SourceKind;
  config: Record<string, unknown>;
  connection_id?: string | null;
  secret_id?: string | null;
  schedule_minutes?: number | null;
  enabled?: boolean;
}
export interface SourcePreview {
  items: { id: string; name: string; skip: string | null; token: string | null }[];
  truncated: boolean;
}
export interface RewriteProposal {
  original: string;
  proposed: string;
  changed: boolean;
  advisory: boolean;
}

export interface RagSource {
  n: number;
  document: string;
  page: number | null;
  chunk_id: string;
  score: number;
  text: string;
  cited: boolean;
}

export interface RagAnswer {
  answer: string;
  sources: RagSource[];
  citations: number[];
  retrieval: { backend: string; mode: string; took_ms: number };
  usage: { tokens_in: number; tokens_out: number; cost_usd: number };
  latency_ms: number;
  prompt: string | null;
  trace_id: string | null;
}

// -------------------------------------------------------------- evaluation

export interface ExpectedPassage {
  document?: string;
  contains?: string;
}
export interface EvalItem {
  question: string;
  expected: ExpectedPassage[];
  reference_answer?: string;
}
export interface EvalSetSummary {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  count: number;
  created_at: string;
  updated_at: string;
}
export interface EvalSet extends EvalSetSummary {
  items: EvalItem[];
}

export type RunKind = 'retrieval_eval' | 'session_judge' | 'simulation';
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'partial' | 'failed' | 'cancelled' | string;

export interface RagRun<R = Record<string, unknown>> {
  id: string;
  workspace_id: string;
  pipeline_id: string | null;
  kind: RunKind;
  status: RunStatus;
  config: Record<string, unknown>;
  progress: { done: number; failed: number; total: number };
  budget_usd: number;
  spent_usd: number;
  error_code: string | null;
  result: R | null;
  created_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JudgeResult {
  score: number | null;
  reason?: string;
  error?: string;
}
export interface EvalItemResult {
  question: string;
  found?: boolean;
  rr?: number;
  judges?: Record<string, JudgeResult>;
  judge_error?: string;
  [k: string]: unknown;
}
export interface EvalResult {
  pipeline?: unknown;
  k_values: number[];
  metrics: Record<string, number | null>;
  items: EvalItemResult[];
}

// -------------------------------------------------------------- guardrails

export type GuardAction = 'off' | 'flag' | 'mask' | 'block';
export interface GuardrailConfig {
  input: {
    pii: { action: GuardAction; kinds: string[] };
    toxicity: { action: GuardAction; threshold: number };
    jailbreak: { action: GuardAction; threshold: number };
  };
  output: {
    pii: { action: GuardAction; kinds: string[] };
    toxicity: { action: GuardAction; threshold: number };
    json_schema: { action: GuardAction; schema: Record<string, unknown> | null };
  };
  llm_judge: { endpoint: string | null; rules: string[]; band: [number, number] };
}
export interface EndpointGuardrails {
  endpoint_id: string;
  endpoint_name: string;
  configured: boolean;
  enabled: boolean;
  config: GuardrailConfig;
  updated_at: string | null;
}
export interface GuardrailListRow {
  endpoint_id: string;
  endpoint_name: string;
  configured: boolean;
  enabled: boolean;
  active: boolean;
  updated_at: string | null;
}
export interface GuardFinding {
  direction: string;
  rule: string;
  action: string;
  score: number | null;
  detector?: string;
  detail?: string | null;
}
export interface GuardrailTry {
  findings: GuardFinding[];
  blocked: boolean;
  text_after: string;
}
export interface GuardrailEvent {
  id: string;
  endpoint_id: string;
  endpoint: string;
  request_id: string;
  direction: string;
  rule: string;
  action: string;
  score: number | null;
  detector: string | null;
  detail: string | null;
  created_at: string;
}
export interface GuardrailEvents {
  total: number;
  by_rule: Record<string, number>;
  items: GuardrailEvent[];
}

// ----------------------------------------------------- conversations, tools

export interface SessionRow {
  session_id: string;
  turns: number;
  first_at: string;
  last_at: string;
  errors: number;
  tokens: number;
  cost_usd: number;
  service: string | null;
  scores: Record<string, number | { score: number | null }>;
}
export interface SessionList {
  total: number;
  items: SessionRow[];
}
export interface SessionTurn {
  trace_id: string;
  started_at: string;
  user: string;
  assistant: string;
  status: string;
  tokens: number;
  judge_score: number | null;
}
export interface SessionScoreRow {
  rubric: string;
  score: number | null;
  reason: string | null;
  turns: number;
  error_code: string | null;
  created_at: string;
  run_id: string | null;
}
export interface ToolStat {
  name: string;
  calls: number;
  errors: number;
  avg_ms?: number;
  error_rate?: number;
  p50_ms?: number;
  p95_ms?: number;
  traces?: number;
}
export interface SessionDetail {
  session_id: string;
  turns: SessionTurn[];
  scores: SessionScoreRow[];
  tools: { calls: number; errors: number; repeated: number; tools: ToolStat[] };
}
export interface ToolMetrics {
  days: number;
  traces_scanned: number;
  traces_with_tools: number;
  tools: ToolStat[];
}
export interface ToolCheck {
  precision?: number | null;
  recall?: number | null;
  in_order?: boolean;
  missing?: string[];
  unexpected?: string[];
  too_few?: string[];
  sequence: string[];
  [k: string]: unknown;
}

export interface SimScenario {
  goal: string;
  persona?: string;
  opening?: string;
}
export interface SimItem {
  session_id: string;
  goal: string;
  turns: { role: 'user' | 'assistant'; content: string }[];
  ended: string;
  scores: Record<string, JudgeResult>;
  error?: string;
}
export interface SimResult {
  metrics: Record<string, number | null>;
  items: SimItem[];
}

export interface PlaygroundCandidate {
  label?: string;
  endpoint: string;
  prompt?: string;
  variables?: Record<string, string>;
  system?: string;
}
export interface PlaygroundResultRow {
  label: string;
  endpoint: string;
  prompt: string | null;
  answer: string | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  latency_ms: number;
  error: string | null;
  params?: Record<string, unknown>;
}
export interface PlaygroundResult {
  results: PlaygroundResultRow[];
  trace_id: string | null;
}
export interface PlaygroundSeed {
  trace_id: string;
  input: string;
  prompt: string | null;
  endpoint: string | null;
  model: string | null;
  output: string;
}

// --------------------------------------------------------------------- api

const w = (ws: string) => `/workspaces/${ws}/ragops`;

export const ragopsApi = {
  sourceKinds: (ws: string) => api.get<SourceKinds>(`${w(ws)}/source-kinds`).then((r) => r.data),
  sources: (pipelineId: string) => api.get<RagSourceRow[]>(`/ragops/pipelines/${pipelineId}/sources`).then((r) => r.data),
  source: (id: string) => api.get<RagSourceRow>(`/ragops/sources/${id}`).then((r) => r.data),
  createSource: (pipelineId: string, body: SourceBody) =>
    api.post<RagSourceRow>(`/ragops/pipelines/${pipelineId}/sources`, body).then((r) => r.data),
  patchSource: (id: string, body: Partial<Omit<SourceBody, 'name' | 'kind'>>) =>
    api.patch<RagSourceRow>(`/ragops/sources/${id}`, body).then((r) => r.data),
  deleteSource: (id: string, documents: boolean) =>
    api.delete(`/ragops/sources/${id}`, { params: { documents } }).then(() => undefined),
  previewSource: (id: string) => api.post<SourcePreview>(`/ragops/sources/${id}/preview`).then((r) => r.data),
  syncSource: (id: string) => api.post<{ status: string }>(`/ragops/sources/${id}/sync`).then((r) => r.data),
  rewriteQuery: (pipelineId: string, body: { question: string; history?: { role: string; content: string }[] }) =>
    api.post<RewriteProposal>(`/ragops/pipelines/${pipelineId}/rewrite-query`, body).then((r) => r.data),
  knowledgePipeline: (ws: string) =>
    api.post<{ pipeline: string | null; added: number; view: RagPipeline | null }>(`${w(ws)}/knowledge-pipeline`).then((r) => r.data),

  summary: (ws: string) => api.get<RagSummary>(`${w(ws)}/summary`).then((r) => r.data),

  pipelines: (ws: string) => api.get<RagPipeline[]>(`${w(ws)}/pipelines`).then((r) => r.data),
  pipeline: (id: string) => api.get<RagPipeline>(`/ragops/pipelines/${id}`).then((r) => r.data),
  createPipeline: (ws: string, body: { name: string; description?: string | null; config?: Partial<RagConfig> }) =>
    api.post<RagPipeline>(`${w(ws)}/pipelines`, body).then((r) => r.data),
  patchPipeline: (id: string, body: { description?: string | null; config?: Partial<{ [K in keyof RagConfig]: Partial<RagConfig[K]> }> }) =>
    api.patch<RagPipeline>(`/ragops/pipelines/${id}`, body).then((r) => r.data),
  deletePipeline: (id: string) => api.delete(`/ragops/pipelines/${id}`).then(() => undefined),

  documents: (id: string) => api.get<RagDoc[]>(`/ragops/pipelines/${id}/documents`).then((r) => r.data),
  addFile: (id: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return api.post<RagDoc>(`/ragops/pipelines/${id}/documents`, fd).then((r) => r.data);
  },
  addText: (id: string, body: { name: string; text: string }) =>
    api.post<RagDoc>(`/ragops/pipelines/${id}/documents/text`, body).then((r) => r.data),
  addFromKnowledge: (id: string, document_ids?: string[]) =>
    api
      .post<RagDoc[]>(`/ragops/pipelines/${id}/documents/from-knowledge`, { document_ids: document_ids ?? null })
      .then((r) => r.data),
  removeDocument: (id: string, docId: string) =>
    api.delete(`/ragops/pipelines/${id}/documents/${docId}`).then(() => undefined),
  rebuild: (id: string) => api.post<RagPipeline>(`/ragops/pipelines/${id}/rebuild`).then((r) => r.data),

  query: (id: string, body: { query: string; top_k?: number; mode?: RetrievalMode; filters?: Record<string, string | string[]> | null; rerank?: Partial<RerankPolicy> | null }) =>
    api.post<RagQueryResult>(`/ragops/pipelines/${id}/query`, body).then((r) => r.data),
  ask: (id: string, body: { question: string; history?: { role: string; content: string }[]; session_id?: string; filters?: Record<string, string | string[]> | null }) =>
    api.post<RagAnswer>(`/ragops/pipelines/${id}/ask`, body).then((r) => r.data),
  deploy: (id: string, serve_name?: string) =>
    api.post<RagPipeline>(`/ragops/pipelines/${id}/deploy`, { serve_name: serve_name || null }).then((r) => r.data),
  undeploy: (id: string) => api.delete<RagPipeline>(`/ragops/pipelines/${id}/deploy`).then((r) => r.data),

  evalSets: (ws: string) => api.get<EvalSetSummary[]>(`${w(ws)}/eval-sets`).then((r) => r.data),
  evalSet: (id: string) => api.get<EvalSet>(`/ragops/eval-sets/${id}`).then((r) => r.data),
  createEvalSet: (ws: string, body: { name: string; description?: string | null; items: EvalItem[] }) =>
    api.post<EvalSet>(`${w(ws)}/eval-sets`, body).then((r) => r.data),
  putEvalSet: (id: string, body: { name: string; description?: string | null; items: EvalItem[] }) =>
    api.put<EvalSet>(`/ragops/eval-sets/${id}`, body).then((r) => r.data),
  deleteEvalSet: (id: string) => api.delete(`/ragops/eval-sets/${id}`).then(() => undefined),
  evaluate: (
    id: string,
    body: { eval_set_id: string; k_values: number[]; judges: string[]; judge_endpoint?: string | null; budget_usd?: number },
  ) => api.post<RagRun<EvalResult>>(`/ragops/pipelines/${id}/evaluate`, body).then((r) => r.data),
  pipelineRuns: (id: string) => api.get<RagRun<EvalResult>[]>(`/ragops/pipelines/${id}/runs`).then((r) => r.data),
  runs: (ws: string, kind?: RunKind) =>
    api.get<RagRun[]>(`${w(ws)}/runs`, { params: kind ? { kind } : {} }).then((r) => r.data),
  run: <R = Record<string, unknown>>(id: string) => api.get<RagRun<R>>(`/ragops/runs/${id}`).then((r) => r.data),
  cancelRun: (id: string) => api.post<RagRun>(`/ragops/runs/${id}/cancel`).then((r) => r.data),

  guardrailList: (ws: string) => api.get<GuardrailListRow[]>(`${w(ws)}/guardrails`).then((r) => r.data),
  guardrails: (endpointId: string) =>
    api.get<EndpointGuardrails>(`/llm-endpoints/${endpointId}/guardrails`).then((r) => r.data),
  putGuardrails: (endpointId: string, body: { enabled: boolean; config: GuardrailConfig }) =>
    api.put<EndpointGuardrails>(`/llm-endpoints/${endpointId}/guardrails`, body).then((r) => r.data),
  deleteGuardrails: (endpointId: string) =>
    api.delete(`/llm-endpoints/${endpointId}/guardrails`).then(() => undefined),
  tryGuardrails: (ws: string, body: { config: GuardrailConfig; text: string; direction: 'input' | 'output' }) =>
    api.post<GuardrailTry>(`${w(ws)}/guardrails/test`, body).then((r) => r.data),
  guardrailEvents: (ws: string, params: { endpoint_id?: string; rule?: string; days?: number; limit?: number; offset?: number }) =>
    api.get<GuardrailEvents>(`${w(ws)}/guardrails/events`, { params }).then((r) => r.data),

  rubrics: (ws: string) =>
    api
      .get<{ answer: Record<string, unknown>; session: Record<string, unknown> }>(`${w(ws)}/rubrics`)
      .then((r) => r.data),
  sessions: (ws: string, params: { q?: string; days?: number; limit?: number; offset?: number } = {}) =>
    api.get<SessionList>(`${w(ws)}/sessions`, { params }).then((r) => r.data),
  session: (ws: string, sessionId: string) =>
    api.get<SessionDetail>(`${w(ws)}/sessions/${encodeURIComponent(sessionId)}`).then((r) => r.data),
  judgeSessions: (
    ws: string,
    body: { session_ids: string[]; endpoint: string; rubrics: string[]; budget_usd?: number },
  ) => api.post<RagRun>(`${w(ws)}/session-judge-runs`, body).then((r) => r.data),
  toolMetrics: (ws: string, days = 7) =>
    api.get<ToolMetrics>(`${w(ws)}/tool-metrics`, { params: { days } }).then((r) => r.data),
  traceToolCheck: (traceId: string, expected: { name: string; min_calls?: number }[]) =>
    api.post<ToolCheck>(`/ragops/traces/${traceId}/tool-check`, { expected }).then((r) => r.data),
  simulate: (
    ws: string,
    body: {
      target: { kind: 'endpoint' | 'pipeline'; name: string };
      simulator_endpoint: string;
      scenarios: SimScenario[];
      max_turns: number;
      judge?: { endpoint: string; rubrics?: string[] } | null;
      emit_traces?: boolean;
      budget_usd?: number;
    },
  ) => api.post<RagRun<SimResult>>(`${w(ws)}/simulations`, body).then((r) => r.data),

  playground: (
    ws: string,
    body: { candidates: PlaygroundCandidate[]; input: string; max_tokens?: number; temperature?: number | null },
  ) => api.post<PlaygroundResult>(`${w(ws)}/playground`, body).then((r) => r.data),
  playgroundSeed: (traceId: string) =>
    api.get<PlaygroundSeed>(`/ragops/playground/from-trace/${traceId}`).then((r) => r.data),
};

/** Whether a stored run is still moving. */
export const runActive = (r: Pick<RagRun, 'status'> | undefined | null) =>
  r?.status === 'queued' || r?.status === 'running';
