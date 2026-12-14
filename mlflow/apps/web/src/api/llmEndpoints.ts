/** LLM endpoints: providers, endpoint aliases, prices, usage and the streaming playground. */

import { api } from '@/api/client';
import { useAuthStore } from '@/state/auth';

export interface LlmPreset {
  kind: string;
  label: string;
  protocol: 'openai' | 'anthropic';
  base_url: string;
  local: boolean;
  needs_key: boolean;
}

export interface LlmConfig {
  enabled: boolean;
  allow_private: boolean;
  plan_caps: {
    max_endpoints: number;
    max_budget_usd: number;
    max_output_tokens: number;
    max_rate_per_min: number;
  } | null;
  max_output_tokens: number;
  presets: LlmPreset[];
}

export interface LlmProvider {
  id: string;
  workspace_id: string;
  name: string;
  kind: string;
  protocol: string;
  base_url: string;
  has_api_key: boolean;
  enabled: boolean;
  local: boolean;
  created_at: string;
}

export interface LlmProviderTestResult {
  ok: boolean;
  reason: string | null;
  status: number | null;
  models: string[];
  latency_ms: number | null;
  local: boolean;
}

export interface LlmEndpoint {
  id: string;
  workspace_id: string;
  name: string;
  primary_provider_id: string;
  primary_provider_name: string | null;
  primary_model: string;
  fallback_provider_id: string | null;
  fallback_provider_name: string | null;
  fallback_model: string | null;
  monthly_budget_usd: number | null;
  max_output_tokens: number;
  rate_limit_per_min: number | null;
  enabled: boolean;
  spent_usd: number;
  reserved_usd: number;
  budget_used_pct: number | null;
  created_at: string;
}

export interface LlmEndpointWrite {
  name?: string;
  primary_provider_id: string;
  primary_model: string;
  fallback_provider_id?: string | null;
  fallback_model?: string | null;
  monthly_budget_usd?: number | null;
  max_output_tokens: number;
  rate_limit_per_min?: number | null;
  enabled: boolean;
}

export interface LlmUsageRow {
  id: string;
  created_at: string;
  endpoint_name: string;
  request_id: string;
  model: string;
  kind: string;
  stream: boolean;
  status: string;
  http_status: number;
  error_code: string | null;
  input_tokens: number;
  output_tokens: number;
  estimated: boolean;
  cost_usd: number;
  latency_ms: number;
  fallback_used: boolean;
}

export interface LlmUsageSeries {
  days: number;
  daily: {
    day: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
    errors: number;
  }[];
  totals: {
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
    errors: number;
    p50_latency_ms: number | null;
    p95_latency_ms: number | null;
  };
  endpoint: LlmEndpoint;
}

export interface LlmPrice {
  model: string;
  input_per_mtok: number;
  output_per_mtok: number;
  source: 'default' | 'custom';
}

export const llmApi = {
  config: (workspace_id?: string) =>
    api
      .get<LlmConfig>('/llm-endpoints/config', { params: workspace_id ? { workspace_id } : {} })
      .then((r) => r.data),
  providers: (ws: string) =>
    api.get<LlmProvider[]>(`/workspaces/${ws}/llm-providers`).then((r) => r.data),
  createProvider: (
    ws: string,
    body: { name: string; kind: string; base_url?: string; api_key?: string },
  ) => api.post<LlmProvider>(`/workspaces/${ws}/llm-providers`, body).then((r) => r.data),
  updateProvider: (
    id: string,
    body: {
      name?: string;
      base_url?: string;
      api_key?: string;
      clear_api_key?: boolean;
      enabled?: boolean;
    },
  ) => api.patch<LlmProvider>(`/llm-providers/${id}`, body).then((r) => r.data),
  deleteProvider: (id: string) => api.delete(`/llm-providers/${id}`).then(() => undefined),
  testProvider: (
    ws: string,
    body: { provider_id?: string; kind?: string; base_url?: string; api_key?: string },
  ) =>
    api
      .post<LlmProviderTestResult>(`/workspaces/${ws}/llm-providers/test`, body)
      .then((r) => r.data),
  endpoints: (ws: string) =>
    api.get<LlmEndpoint[]>(`/workspaces/${ws}/llm-endpoints`).then((r) => r.data),
  createEndpoint: (ws: string, body: LlmEndpointWrite) =>
    api.post<LlmEndpoint>(`/workspaces/${ws}/llm-endpoints`, body).then((r) => r.data),
  updateEndpoint: (id: string, body: Record<string, unknown>) =>
    api.patch<LlmEndpoint>(`/llm-endpoints/${id}`, body).then((r) => r.data),
  deleteEndpoint: (id: string) => api.delete(`/llm-endpoints/${id}`).then(() => undefined),
  usageSeries: (id: string, days = 30) =>
    api
      .get<LlmUsageSeries>(`/llm-endpoints/${id}/usage`, { params: { days } })
      .then((r) => r.data),
  usage: (ws: string, endpoint_id?: string) =>
    api
      .get<LlmUsageRow[]>(`/workspaces/${ws}/llm-usage`, {
        params: { limit: 50, ...(endpoint_id ? { endpoint_id } : {}) },
      })
      .then((r) => r.data),
  prices: (ws: string) =>
    api.get<LlmPrice[]>(`/workspaces/${ws}/llm-prices`).then((r) => r.data),
  putPrice: (ws: string, body: Omit<LlmPrice, 'source'>) =>
    api.put<LlmPrice>(`/workspaces/${ws}/llm-prices`, body).then((r) => r.data),
  deletePrice: (ws: string, model: string) =>
    api.delete(`/workspaces/${ws}/llm-prices`, { params: { model } }).then(() => undefined),
};

export interface PlaygroundMessage {
  role: 'user' | 'assistant' | 'system';
  content: string;
}

export interface PlaygroundDone {
  requestId: string | null;
  costUsd: number | null;
  inputTokens: number | null;
  outputTokens: number | null;
}

interface StreamChunk {
  error?: { code?: string; message?: string };
  choices?: { delta?: { content?: string } }[];
  usage?: { prompt_tokens?: number; completion_tokens?: number; cost_usd?: number };
}

/**
 * Streams one chat completion through the gateway with the signed-in session.
 * Calls `onDelta` per text piece; resolves with the final usage. Abort with `signal`.
 */
export async function streamChat(
  ws: string,
  endpoint: string,
  messages: PlaygroundMessage[],
  onDelta: (text: string) => void,
  signal?: AbortSignal,
): Promise<PlaygroundDone> {
  const token = useAuthStore.getState().accessToken;
  const res = await fetch('/llm/v1/chat/completions', {
    method: 'POST',
    signal,
    headers: {
      'content-type': 'application/json',
      'x-workspace-id': ws,
      ...(token ? { authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      model: endpoint,
      messages,
      stream: true,
      stream_options: { include_usage: true },
    }),
  });
  const requestId = res.headers.get('x-request-id');
  if (!res.ok || !res.body) {
    let code = `http_${res.status}`;
    let detail = '';
    try {
      const body = (await res.json()) as { code?: string; detail?: string };
      code = body.code ?? code;
      detail = typeof body.detail === 'string' ? body.detail : '';
    } catch {
      /* not JSON */
    }
    throw Object.assign(new Error(detail || code), { code });
  }
  const done: PlaygroundDone = { requestId, costUsd: null, inputTokens: null, outputTokens: null };
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done: finished } = await reader.read();
    if (finished) break;
    buffer += decoder.decode(value, { stream: true });
    let idx = buffer.indexOf('\n\n');
    while (idx >= 0) {
      const event = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      idx = buffer.indexOf('\n\n');
      const line = event.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const payload = line.slice(5).trim();
      if (payload === '[DONE]') return done;
      let chunk: StreamChunk;
      try {
        chunk = JSON.parse(payload) as StreamChunk;
      } catch {
        continue;
      }
      if (chunk.error) {
        throw Object.assign(new Error(chunk.error.message ?? 'stream failed'), {
          code: chunk.error.code ?? 'llm_stream_failed',
        });
      }
      const piece = chunk.choices?.[0]?.delta?.content;
      if (piece) onDelta(piece);
      if (chunk.usage) {
        done.inputTokens = chunk.usage.prompt_tokens ?? null;
        done.outputTokens = chunk.usage.completion_tokens ?? null;
        done.costUsd = chunk.usage.cost_usd ?? null;
      }
    }
  }
  return done;
}
