/** Feature platform: online store backends, streaming ingestion, request-time transforms, warehouse joins
 * (see services/api `api/feature_platform.py`). */

import { api } from './client';

export type OnlineStoreKind = 'db' | 'redis';
export type StreamKind = 'platform' | 'redis_streams' | 'kafka';
export type FieldType = 'int' | 'float' | 'string' | 'bool' | 'timestamp';
export type JoinEngine = 'auto' | 'local' | 'warehouse';

export interface StoreBackends {
  db: { available: boolean };
  redis: { available: boolean; reason?: string | null; [k: string]: unknown };
  cache: { seconds: number; max_entries: number; [k: string]: unknown };
  kafka_available: boolean;
  platform_streams_available: boolean;
}

export interface OnlineBenchmark {
  feature_view_id: string;
  store: OnlineStoreKind;
  samples: number;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  mean_ms?: number;
}

export interface StreamReject {
  at: string;
  code: string;
  message: string;
}

export interface FeatureStream {
  id: string;
  feature_view_id: string;
  name: string;
  kind: StreamKind;
  input: string | null;
  group: string | null;
  start: 'latest' | 'earliest';
  max_batch: number | null;
  max_per_second: number | null;
  hosts: string | null;
  has_secret: boolean;
  suite_id: string | null;
  enabled: boolean;
  state: string;
  processed_messages: number;
  processed_rows: number;
  rejected_rows: number;
  error_count: number;
  last_error: string | null;
  last_message_at: string | null;
  recent_rejects: StreamReject[];
  created_at: string | null;
}

export interface FeatureStreamList {
  items: FeatureStream[];
  limits: { max_feature_stream_ingests: number | null; streams: number };
  platform_available: boolean;
  kafka_available: boolean;
}

export interface FeatureStreamCreate {
  name: string;
  kind: StreamKind;
  input: string;
  group?: string;
  start?: 'latest' | 'earliest';
  max_batch?: number;
  max_per_second?: number;
  url?: string;
  hosts?: string;
  username?: string;
  password?: string;
  security_protocol?: string;
  suite_id?: string | null;
}

export interface TransformInput {
  name: string;
  dtype: FieldType;
}

export interface TransformOutput {
  name: string;
  expr: string;
  dtype: FieldType;
  description?: string | null;
}

export interface FeatureTransform {
  id: string;
  workspace_id: string;
  project_id: string | null;
  name: string;
  description: string | null;
  inputs: TransformInput[];
  outputs: TransformOutput[];
  owner_id: string | null;
  created_at: string | null;
  updated_at: string | null;
  deployments?: { id: string; name: string }[];
}

export interface FeatureTransformList {
  items: FeatureTransform[];
  limits: { max_feature_transforms: number | null };
  max_rows_per_request: number;
}

export interface TransformBody {
  name: string;
  description?: string | null;
  inputs: TransformInput[];
  outputs: TransformOutput[];
}

export interface TransformPreview {
  rows: Record<string, unknown>[];
  errors: Record<string, string>;
}

export interface TrainingSetSql {
  pushable: boolean;
  reason: string | null;
  detail: string | null;
  sql: string | null;
  dialect: string | null;
}

export const featPlatformApi = {
  backends: () => api.get<StoreBackends>('/feature-store/backends').then((r) => r.data),
  benchmark: (viewId: string, samples = 200) =>
    api
      .get<OnlineBenchmark>(`/feature-views/${viewId}/online-benchmark`, { params: { samples } })
      .then((r) => r.data),
  streams: (viewId: string) =>
    api.get<FeatureStreamList>(`/feature-views/${viewId}/streams`).then((r) => r.data),
  createStream: (viewId: string, body: FeatureStreamCreate) =>
    api.post<FeatureStream>(`/feature-views/${viewId}/streams`, body).then((r) => r.data),
  patchStream: (id: string, body: { enabled?: boolean; name?: string; suite_id?: string | null }) =>
    api.patch<FeatureStream>(`/feature-streams/${id}`, body).then((r) => r.data),
  deleteStream: (id: string) => api.delete<void>(`/feature-streams/${id}`).then((r) => r.data),
  transforms: (wsId: string) =>
    api.get<FeatureTransformList>(`/workspaces/${wsId}/feature-transforms`).then((r) => r.data),
  createTransform: (wsId: string, body: TransformBody) =>
    api.post<FeatureTransform>(`/workspaces/${wsId}/feature-transforms`, body).then((r) => r.data),
  previewTransform: (
    wsId: string,
    body: { inputs: TransformInput[]; outputs: TransformOutput[]; rows: Record<string, unknown>[] },
  ) =>
    api
      .post<TransformPreview>(`/workspaces/${wsId}/feature-transforms/preview`, body)
      .then((r) => r.data),
  deleteTransform: (id: string) => api.delete<void>(`/feature-transforms/${id}`).then((r) => r.data),
  deploymentTransforms: (depId: string) =>
    api
      .get<{ items: FeatureTransform[] }>(`/deployments/${depId}/feature-transforms`)
      .then((r) => r.data.items),
  setDeploymentTransforms: (depId: string, transformIds: string[]) =>
    api
      .put<{ items: FeatureTransform[] }>(`/deployments/${depId}/feature-transforms`, {
        transforms: transformIds.map((transform_id) => ({ transform_id })),
      })
      .then((r) => r.data.items),
  trainingSetSql: (
    wsId: string,
    body: {
      label_data_source_id: string;
      key_map?: Record<string, string>;
      timestamp_column?: string | null;
      features: { feature_view_id: string; features?: string[] }[];
    },
  ) => api.post<TrainingSetSql>(`/workspaces/${wsId}/training-sets/sql`, body).then((r) => r.data),
};

/** Parse sample rows typed as one JSON object per line (or a JSON array); null when malformed. */
export function parseSampleRows(text: string): Record<string, unknown>[] | null {
  const raw = text.trim();
  if (!raw) return null;
  try {
    const v: unknown = raw.startsWith('[')
      ? JSON.parse(raw)
      : raw
          .split('\n')
          .filter((l) => l.trim())
          .map((l) => JSON.parse(l) as unknown);
    if (!Array.isArray(v) || v.length === 0 || v.length > 50) return null;
    if (!v.every((x) => x && typeof x === 'object' && !Array.isArray(x))) return null;
    return v as Record<string, unknown>[];
  } catch {
    return null;
  }
}

/** Input fields a set of formulas reads: every `[name]` or bare identifier not defined by an earlier output. */
export function guessInputs(outputs: { name: string; expr: string }[]): string[] {
  const defined = new Set<string>();
  const found: string[] = [];
  const words = new Set([
    'if', 'coalesce', 'isnull', 'notnull', 'isin', 'abs', 'round', 'floor', 'ceil', 'sqrt', 'log', 'least',
    'greatest', 'year', 'month', 'day', 'dayofweek', 'dayofyear', 'quarter', 'hour', 'days_between', 'lower',
    'upper', 'trim', 'len', 'contains', 'startswith', 'endswith', 'concat', 'replace', 'to_number', 'to_text',
    'to_date', 'and', 'or', 'not', 'true', 'false', 'null',
  ]);
  for (const o of outputs) {
    const text = o.expr.replace(/'[^']*'|"[^"]*"/g, ' ');
    const names = [...text.matchAll(/\[([^\]]+)\]/g)].map((m) => m[1]!);
    const bare = [...text.replace(/\[[^\]]+\]/g, ' ').matchAll(/[A-Za-z_][A-Za-z0-9_]*\b(?!\s*\()/g)]
      .map((m) => m[0])
      .filter((w) => !words.has(w.toLowerCase()));
    for (const n of [...names, ...bare]) {
      if (!defined.has(n) && !found.includes(n)) found.push(n);
    }
    defined.add(o.name);
  }
  return found;
}
