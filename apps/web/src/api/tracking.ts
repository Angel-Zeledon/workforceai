/**
 * Typed client of the v2 native tracking API (`/api/v1/tracking`): experiment
 * management, run search, notes, inputs, artifact browsing and previews, and
 * logged models. The first-generation calls (get a run, metric series, ONNX
 * register, compare) stay in `trackingApi` of `endpoints.ts`.
 */
import { api } from '@/api/client';
import type { RunStatus, TrackingRun } from '@/api/types';

// ------------------------------------------------------------------ types

export type TrackingView = 'active' | 'deleted' | 'all';

export interface TrackingExperiment {
  id: string;
  project_id: string | null;
  name: string;
  description?: string | null;
  tags?: Record<string, string>;
  /** Number of runs, when the server counts them. */
  runs?: number;
  deleted?: boolean;
  created_at?: string;
}

export interface TrackingSearchRequest {
  experiment_ids?: string[];
  project_id?: string;
  filter?: string;
  order_by?: string[];
  max_results?: number;
  page_token?: string | null;
  view?: TrackingView;
  include?: ('params' | 'tags' | 'metrics')[];
}

export interface TrackingSearchRun {
  id: string;
  name: string | null;
  experiment_id: string;
  status: RunStatus;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  parent_run_id: string | null;
  created_by: string;
  params: Record<string, string>;
  tags: Record<string, string>;
  metrics: Record<string, number>;
  /** Number of nested runs, when the server reports it (otherwise unknown). */
  children?: number;
}

export interface TrackingSearchResponse {
  runs: TrackingSearchRun[];
  next_page_token: string | null;
  total: number | null;
}

export interface TrackingInput {
  dataset_id?: string | null;
  /** Data source of the dataset version, when the server knows it (used for the link). */
  data_source_id?: string | null;
  name: string | null;
  digest: string | null;
  source_type?: string | null;
  source?: string | null;
  context?: string | null;
  schema?: unknown;
  profile?: unknown;
}

export interface TrackingSignatureField {
  name?: string | null;
  type: string;
}

export interface TrackingLoggedModel {
  id: string;
  name: string;
  flavor: string;
  model_type?: string | null;
  status: 'pending' | 'ready' | 'failed';
  signature?: { inputs?: TrackingSignatureField[]; outputs?: TrackingSignatureField[] } | null;
  file_count?: number;
  file_bytes?: number;
  run_id?: string | null;
  experiment_id?: string;
  created_at?: string;
  tags?: Record<string, string>;
  metrics?: Record<string, number>;
  params?: Record<string, string>;
}

/** Fields the v2 server adds to the run of `GET /tracking/runs/{id}`. */
export interface TrackingRunExtras {
  parent_run_id: string | null;
  notes: string | null;
  children: number;
  inputs: TrackingInput[];
  models: TrackingLoggedModel[];
  deleted: boolean;
}

export type TrackingRunV2 = TrackingRun & Partial<TrackingRunExtras>;

export interface TrackingArtifactEntry {
  name: string;
  /** Full path from the run root. */
  path: string;
  is_dir: boolean;
  size_bytes: number | null;
}

export interface TrackingArtifactList {
  path: string;
  entries: TrackingArtifactEntry[];
}

export interface TrackingFilesUrl {
  url: string;
  expires_in: number | null;
  /** True when `url` is a presigned object-store address (no auth header needed). */
  direct: boolean;
}

export type TrackingPreview =
  | { kind: 'image'; url?: string }
  | { kind: 'csv'; columns: string[]; rows: string[][]; truncated?: boolean; queryable?: boolean }
  | { kind: 'table'; queryable?: boolean }
  | { kind: 'audio'; content_type?: string }
  | { kind: 'json'; data: unknown; truncated?: boolean }
  | { kind: 'text'; text: string; truncated?: boolean }
  | { kind: 'html'; text?: string; html?: string; truncated?: boolean }
  | { kind: 'confusion_matrix'; labels: string[]; matrix: number[][] }
  | { kind: 'binary'; size_bytes?: number };

export interface TrackingRegisteredVersion {
  id?: string;
  name?: string;
  registered_model_name?: string;
  version: number;
  /** False for a model made from user files: it can be downloaded but not deployed here. */
  deployable?: boolean;
}

// -------------------------------------------------------------------- api

const enc = (path: string) => path.split('/').map(encodeURIComponent).join('/');
const arr = <T>(d: unknown, key: string): T[] =>
  Array.isArray(d) ? (d as T[]) : (((d as Record<string, unknown> | null)?.[key] as T[] | undefined) ?? []);

type RawListing = { path?: string; items?: Omit<TrackingArtifactEntry, 'name'>[]; entries?: TrackingArtifactEntry[] };

/** The server answers `{path, items: [{path, is_dir, size_bytes}]}`; the UI also wants each entry's base name. */
export const toArtifactList = (d: RawListing | null | undefined): TrackingArtifactList => {
  if (d?.entries) return { path: d.path ?? '', entries: d.entries };
  const entries = (d?.items ?? []).map((e) => ({ ...e, name: e.path.split('/').filter(Boolean).pop() ?? e.path }));
  return { path: d?.path ?? '', entries };
};

export const trackingV2Api = {
  // experiments
  experiments: (params: { project_id?: string; workspace_id?: string; view?: TrackingView } = {}) =>
    api.get<unknown>('/tracking/experiments', { params }).then((r) => arr<TrackingExperiment>(r.data, 'experiments')),
  updateExperiment: (id: string, body: { name?: string; description?: string; tags?: Record<string, string> }) =>
    api.patch<TrackingExperiment>(`/tracking/experiments/${id}`, body).then((r) => r.data),
  deleteExperiment: (id: string) => api.delete(`/tracking/experiments/${id}`).then(() => undefined),
  restoreExperiment: (id: string) =>
    api.post<TrackingExperiment>(`/tracking/experiments/${id}/restore`).then((r) => r.data),

  // runs
  search: (body: TrackingSearchRequest) =>
    api.post<TrackingSearchResponse>('/tracking/runs/search', body).then((r) => r.data),
  /** Nested runs of a run: a search on the parent attribute. */
  children: (parentId: string, scope: Pick<TrackingSearchRequest, 'experiment_ids' | 'project_id' | 'view'>) =>
    api
      .post<TrackingSearchResponse>('/tracking/runs/search', {
        ...scope,
        filter: `attributes.parent_run_id = '${parentId.replace(/'/g, "\\'")}'`,
        max_results: 100,
        include: ['params', 'tags', 'metrics'],
      })
      .then((r) => r.data),
  patchRun: (id: string, body: { name?: string; notes?: string }) =>
    api.patch<TrackingRunV2>(`/tracking/runs/${id}`, body).then((r) => r.data),
  deleteRun: (id: string) => api.delete(`/tracking/runs/${id}`).then(() => undefined),
  restoreRun: (id: string) => api.post(`/tracking/runs/${id}/restore`).then(() => undefined),
  deleteTag: (id: string, key: string) =>
    api.delete(`/tracking/runs/${id}/tags/${encodeURIComponent(key)}`).then(() => undefined),
  addInputs: (id: string, datasets: Partial<TrackingInput>[]) =>
    api.post(`/tracking/runs/${id}/inputs`, { datasets }).then((r) => r.data),

  // artifacts
  artifacts: (id: string, path = '') =>
    api
      .get<RawListing>(`/tracking/runs/${id}/artifacts`, { params: path ? { path } : {} })
      .then((r) => toArtifactList(r.data)),
  deleteFile: (id: string, path: string) =>
    api.delete(`/tracking/runs/${id}/files/${enc(path)}`).then(() => undefined),
  filesUrl: (id: string, path: string) =>
    api.get<TrackingFilesUrl>(`/tracking/runs/${id}/files-url/${enc(path)}`).then((r) => r.data),
  preview: (id: string, path: string) =>
    api.get<TrackingPreview>(`/tracking/runs/${id}/preview/${enc(path)}`).then((r) => r.data),
  /** Inline bytes of an image through the API client (keeps the auth header). */
  rawBlob: (id: string, path: string) =>
    api.get<Blob>(`/tracking/runs/${id}/raw/${enc(path)}`, { responseType: 'blob' }).then((r) => r.data),
  fileBlob: (id: string, path: string) =>
    api.get<Blob>(`/tracking/runs/${id}/files/${enc(path)}`, { responseType: 'blob' }).then((r) => r.data),

  // logged models
  models: (experimentId: string) =>
    api
      .get<unknown>(`/tracking/experiments/${experimentId}/models`)
      .then((r) => arr<TrackingLoggedModel>(r.data, 'models')),
  model: (id: string) => api.get<TrackingLoggedModel>(`/tracking/models/${id}`).then((r) => r.data),
  modelArtifacts: (id: string, path = '') =>
    api
      .get<RawListing>(`/tracking/models/${id}/artifacts`, { params: path ? { path } : {} })
      .then((r) => toArtifactList(r.data)),
  modelFileBlob: (id: string, path: string) =>
    api.get<Blob>(`/tracking/models/${id}/files/${enc(path)}`, { responseType: 'blob' }).then((r) => r.data),
  registerModel: (id: string, body: { registered_model_name: string; description?: string; tags?: Record<string, string> }) =>
    api.post<TrackingRegisteredVersion>(`/tracking/models/${id}/register`, body).then((r) => r.data),
};
