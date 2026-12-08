/**
 * Text classification: prepare a text column of an uploaded CSV, train, read the
 * results. Contract: `services/api/pycaret_server/api/text_features.py`.
 * Kept out of `endpoints.ts` (like images) so list screens do not depend on it.
 */
import { api } from './client';

const enc = encodeURIComponent;

export interface TextCapabilities {
  enabled: boolean;
  model_available: boolean;
  max_rows: number;
  max_chars: number;
  max_tokens: number;
  max_classes: number;
  /** Minutes of preparing time the plan allows. */
  embed_minutes: number;
  /** Algorithm ids the server ranks for text. */
  algorithms: string[];
  predict: { max_rows: number; max_chars: number };
  languages: string[];
  model: { id: string; name: string; licence: string; dim: number } | null;
}

/** Text classification works on this server (feature on and the model installed). */
export function textAvailable(caps: TextCapabilities | undefined | null): boolean {
  return !!caps && caps.enabled && caps.model_available;
}

export type TextPrepStatus = 'queued' | 'running' | 'ready' | 'failed';

export interface TextPrep {
  status: TextPrepStatus;
  job_id: string | null;
  text_column: string;
  target: string;
  done: number;
  total: number;
  data_source_id?: string;
  error?: { code: string; message?: string; [param: string]: unknown } | null;
  rows?: number;
  unique_texts?: number;
  tokens_truncated?: number;
  chars_truncated?: number;
  rows_capped?: boolean;
  skipped_empty?: number;
  skipped_label?: number;
  dropped_classes?: number;
  max_tokens?: number;
  max_chars?: number;
  seconds?: number;
  texts_per_s?: number | null;
  classes?: Record<string, number>;
}

export interface TextTrainResult {
  project_id: string;
  pipeline_spec_id: string;
  experiment_id: string;
  run_id: string;
  features_data_source_id: string;
}

export const textFeaturesApi = {
  capabilities: (workspace_id: string) =>
    api
      .get<TextCapabilities>(`/workspaces/${enc(workspace_id)}/text-features/capabilities`)
      .then((r) => r.data),
  get: (source_id: string) =>
    api
      .get<{ text_features: TextPrep | null }>(`/data-sources/${enc(source_id)}/text-features`)
      .then((r) => r.data.text_features),
  start: (source_id: string, body: { text_column: string; target_column: string }) =>
    api
      .post<{ job_id: string; text_features: TextPrep }>(`/data-sources/${enc(source_id)}/text-features`, body)
      .then((r) => r.data),
  train: (source_id: string) =>
    api.post<TextTrainResult>(`/data-sources/${enc(source_id)}/text-train`).then((r) => r.data),
};

// ───────────────────────────────────────────────────────────────── results

export interface TextSample {
  /** Excerpt of the original text; null once the CSV is gone. */
  text: string | null;
  actual: string;
  predicted: string;
  correct: boolean;
  top: { label: string; p: number }[];
}

export interface TextResults {
  classes: string[];
  matrix: number[][];
  rows: number;
  accuracy: number | null;
  samples: TextSample[];
  source_id: string | null;
  source_available: boolean;
  prep: Partial<TextPrep> | null;
}

export const textResultsApi = {
  get: (run_id: string, trial_id: string) =>
    api
      .get<TextResults>(`/runs/${enc(run_id)}/trials/${enc(trial_id)}/text-results`)
      .then((r) => r.data),
};

/** A run trained on text: its snapshot carries the `text_features` block. */
export function textRunInfo(
  snapshot: Record<string, unknown> | null | undefined,
): { source_id: string | null; text_column: string; classes: string[] } | null {
  const block = snapshot?.text_features;
  if (!block || typeof block !== 'object' || Array.isArray(block)) return null;
  const b = block as { source_id?: unknown; text_column?: unknown; classes?: unknown };
  if (typeof b.text_column !== 'string') return null;
  return {
    source_id: typeof b.source_id === 'string' ? b.source_id : null,
    text_column: b.text_column,
    classes: Array.isArray(b.classes) ? b.classes.filter((c): c is string => typeof c === 'string') : [],
  };
}

// ───────────────────────────────────────────────────────────────── predict

export interface TextPrediction {
  index: number;
  prediction: string;
  probabilities?: Record<string, number>;
}

export interface TextPredictResponse {
  predictions: TextPrediction[];
  model?: import('./types').ModelIdentity | null;
  latency_ms: number | null;
  text_truncated?: boolean[];
  request_id: string;
}

export const textPredictApi = {
  predict: (endpoint_slug: string, column: string, texts: readonly string[]) =>
    api
      .post<TextPredictResponse>(`/deployments/${enc(endpoint_slug)}/predict`, {
        rows: texts.map((t) => ({ [column]: t })),
      })
      .then((r) => r.data),
};
