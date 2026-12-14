/** Gateway cost optimizer: answer cache, cheap-first routing and the cost dashboard. */
import { api } from '@/api/client';

export interface CacheSettings {
  enabled: boolean;
  mode: 'exact' | 'semantic';
  ttl_seconds: number;
  threshold: number;
  max_entries: number;
  scope: 'endpoint' | 'user';
  max_temperature: number;
}
export interface RouteSettings {
  enabled: boolean;
  cheap_provider_id: string;
  cheap_model: string;
  max_input_tokens: number;
  simple_only: boolean;
  percent: number;
  escalate_on: ('empty' | 'refusal')[];
}
export interface OptimizerState {
  cache: CacheSettings;
  routing: RouteSettings | null;
  stats: { entries: number; hits: number; saved_micro: number };
  limits: {
    cache_enabled: boolean;
    max_ttl_seconds: number;
    max_entries: number;
    workspace_entries: number;
    workspace_cap: number | null;
  };
}
export interface CostRow {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_micro: number;
  cache_hits: number;
  routed: number;
  fallbacks: number;
  saved_micro: number;
  errors: number;
}
export interface CostReport {
  days: number;
  totals: CostRow & { spend_without_optimizer_micro: number; cache_hit_rate: number; fallback_rate: number };
  daily: (CostRow & { day: string })[];
  by_endpoint: (CostRow & { endpoint: string })[];
  by_model: (CostRow & { model: string })[];
  budgets: { endpoint_id: string; endpoint: string; budget_micro: number; spent_micro: number; reserved_micro: number }[];
}

export const llmOptimizerApi = {
  get: (endpointId: string) => api.get<OptimizerState>(`/llm-endpoints/${endpointId}/optimizer`).then((r) => r.data),
  putCache: (endpointId: string, body: Partial<CacheSettings>) =>
    api.put<{ cache: CacheSettings }>(`/llm-endpoints/${endpointId}/cache`, body).then((r) => r.data),
  deleteCache: (endpointId: string) => api.delete(`/llm-endpoints/${endpointId}/cache`).then(() => undefined),
  purgeCache: (endpointId: string) =>
    api.post<{ removed: number }>(`/llm-endpoints/${endpointId}/cache/purge`).then((r) => r.data),
  putRouting: (endpointId: string, body: Omit<RouteSettings, 'enabled'> & { enabled?: boolean }) =>
    api.put<{ routing: RouteSettings }>(`/llm-endpoints/${endpointId}/routing`, body).then((r) => r.data),
  deleteRouting: (endpointId: string) => api.delete(`/llm-endpoints/${endpointId}/routing`).then(() => undefined),
  costs: (ws: string, days: number, endpointId?: string) =>
    api
      .get<CostReport>(`/workspaces/${ws}/llm/costs`, { params: { days, ...(endpointId ? { endpoint_id: endpointId } : {}) } })
      .then((r) => r.data),
};
