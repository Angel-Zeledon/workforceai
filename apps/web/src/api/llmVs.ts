/** LLM candidates vs classic models: availability + cost preview, and the shared ranking of a run. */

import { api } from '@/api/client';
import type { LlmSelection } from '@/api/types';

/** Why LLM candidates are not offered (the section is hidden, or shows one line). */
export type LlmVsReason =
  | 'flag_off'
  | 'demo'
  | 'no_endpoint'
  | 'not_classification'
  | 'no_text_column'
  | 'no_data'
  | 'group_split';

export interface LlmVsEndpoint {
  alias: string;
  model: string;
  price_known: boolean;
  input_per_mtok: number | null;
  output_per_mtok: number | null;
  local: boolean;
  budget_remaining_usd: number | null;
}

export interface LlmVsEstimate {
  alias: string;
  mode: 'zero_shot' | 'few_shot';
  k: number;
  rows: number;
  tokens_in: number;
  tokens_out: number;
  price_known: boolean;
  cost_usd: number | null;
  fits_budget: boolean;
  budget_remaining_usd: number | null;
  local: boolean;
}

export interface LlmVsTemplate {
  version: number;
  system: string;
  user: string;
  zero_shot_user: string;
}

export interface LlmVsPreview {
  available: boolean;
  reason: LlmVsReason | null;
  text_columns: string[];
  text_column: string | null;
  labels: string[];
  holdout_rows: number | null;
  sample_rows: number | null;
  template: LlmVsTemplate;
  default_rows: number;
  max_rows: number;
  max_shots: number;
  endpoints: LlmVsEndpoint[];
  estimates: LlmVsEstimate[];
  total_cost_usd: number | null;
}

export interface LlmVsRow {
  kind: 'llm' | 'classic';
  id: string;
  rank: number | null;
  name: string;
  model: string;
  status: string;
  error_code: string | null;
  accuracy: number | null;
  f1_macro: number | null;
  f1_weighted: number | null;
  /** Measured, ms per prediction. */
  latency_ms: number | null;
  latency_p95_ms: number | null;
  /** LLM: from usage. Classic: 0 (`cost_kind` = `self_hosted`). */
  cost_per_1k_usd: number | null;
  cost_kind: 'usage' | 'self_hosted';
  deployable: boolean;
  baseline?: boolean;
  // LLM only
  mode?: 'zero_shot' | 'few_shot';
  k?: number;
  rows_planned?: number;
  rows_done?: number;
  invalid?: number | null;
  failed?: number | null;
  timeouts?: number | null;
  not_run?: number | null;
  stopped_by_budget?: boolean;
  spent_usd?: number | null;
  labels?: string[];
}

export interface LlmVsComparison {
  has_candidates: boolean;
  status: 'none' | 'running' | 'done';
  classic_status: 'none' | 'waiting' | 'scoring' | 'done';
  rows: LlmVsRow[];
  text_column?: string;
  max_rows?: number;
  estimate_usd?: number | null;
  template: LlmVsTemplate;
}

export const llmVsApi = {
  preview: (
    specId: string,
    body: { data_source_id?: string | null; llm?: LlmSelection | null },
  ) =>
    api
      .post<LlmVsPreview>(`/pipeline-specs/${specId}/llm-vs/preview`, body)
      .then((r) => r.data),
  comparison: (runId: string) =>
    api.get<LlmVsComparison>(`/runs/${runId}/llm-vs`).then((r) => r.data),
  cancel: (runId: string) =>
    api.post<{ cancelled: number }>(`/runs/${runId}/llm-vs/cancel`).then((r) => r.data),
};
