/**
 * Image classification (vision phase 1): image sources, their prepared
 * features, the image view of a run's results and the image predict route.
 *
 * Kept out of `endpoints.ts` (like the LLM routes) so the screens that only
 * list data sources do not depend on it. Contract:
 * `services/api/pycaret_server/api/image_sources.py` and `image_predict.py`.
 */
import { api } from './client';
import type { DataSource } from './types';

const enc = encodeURIComponent;

// ───────────────────────────────────────────────────────────── capabilities

export interface ImageCapabilities {
  enabled: boolean;
  model_available: boolean;
  formats: string[];
  max_images: number;
  max_zip_mb: number;
  max_image_mb: number;
  max_megapixels: number;
  /** Minutes of preparing time the plan allows. */
  embed_minutes: number;
  /** Algorithm ids the server ranks for photos. */
  algorithms: string[];
  predict: { max_images: number; max_image_mb: number };
  model: { id: string; name: string; licence: string; dim: number } | null;
}

/** Images work on this server (feature on and the model installed). */
export function imagesAvailable(caps: ImageCapabilities | undefined | null): boolean {
  return !!caps && caps.enabled && caps.model_available;
}

// ──────────────────────────────────────────────────────────────── sources

export interface ImageClassInfo {
  label: string;
  count: number;
  /** sha256 of up to 8 sample images. */
  preview: string[];
}

export type ImageWarningCode =
  | 'unsupported_format'
  | 'unreadable'
  | 'too_large'
  | 'too_many_pixels'
  | 'unlabelled'
  | 'duplicate_in_class'
  | 'duplicate_across_classes'
  | 'too_few_per_class'
  | 'class_imbalance'
  | 'csv_unmatched';

export interface ImageWarning {
  code: ImageWarningCode | (string & Record<never, never>);
  count: number;
  examples: string[];
  /** `too_few_per_class`: the recommended minimum. */
  min?: number;
  /** `class_imbalance`: largest class over smallest. */
  ratio?: number;
  [extra: string]: unknown;
}

export type FeaturesStatus = 'queued' | 'running' | 'ready' | 'failed';

export interface ImageFeatures {
  status: FeaturesStatus;
  job_id: string | null;
  done: number;
  total: number;
  cached?: number;
  images_per_s?: number;
  data_source_id?: string;
  error?: { code: string; message?: string; [param: string]: unknown } | null;
  dim?: number;
  model_id?: string;
  embedded?: number;
  skipped?: number;
  seconds?: number;
}

export interface ImageSource {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  kind: 'images';
  created_at: string;
  n_images: number;
  classes: ImageClassInfo[];
  warnings: ImageWarning[];
  ignored_entries: number;
  size_bytes: number;
  features: ImageFeatures | null;
}

export interface ImageListItem {
  sha256: string;
  label: string;
  name: string;
  w: number;
  h: number;
}

export interface ImagePage {
  total: number;
  offset: number;
  items: ImageListItem[];
}

export interface ImageTrainResult {
  project_id: string;
  pipeline_spec_id: string;
  experiment_id: string;
  run_id: string;
  features_data_source_id: string;
}

export type ThumbSize = 96 | 160 | 320;

/** Path (below `/api/v1`) of a thumbnail; fetch it with the bearer token. */
export function thumbPath(sourceId: string, sha256: string, size: ThumbSize): string {
  return `/image-sources/${enc(sourceId)}/images/${enc(sha256)}/thumb?size=${size}`;
}

/** Path (below `/api/v1`) of the full photo. */
export function fullImagePath(sourceId: string, sha256: string): string {
  return `/image-sources/${enc(sourceId)}/images/${enc(sha256)}`;
}

export const imageSourcesApi = {
  capabilities: (workspace_id: string) =>
    api
      .get<ImageCapabilities>(`/workspaces/${enc(workspace_id)}/image-sources/capabilities`)
      .then((r) => r.data),
  list: (workspace_id: string) =>
    api.get<ImageSource[]>(`/workspaces/${enc(workspace_id)}/image-sources`).then((r) => r.data),
  get: (id: string) => api.get<ImageSource>(`/image-sources/${enc(id)}`).then((r) => r.data),
  /** ZIP upload (up to ~200 MB), with upload progress and cancel. */
  upload: (
    workspace_id: string,
    body: { file: File; name: string; description?: string; labels?: File | null },
    opts: { onProgress?: (fraction: number) => void; signal?: AbortSignal } = {},
  ) => {
    const fd = new FormData();
    fd.append('file', body.file);
    fd.append('name', body.name);
    if (body.description) fd.append('description', body.description);
    if (body.labels) fd.append('labels', body.labels);
    return api
      .post<ImageSource>(`/workspaces/${enc(workspace_id)}/image-sources`, fd, {
        // A 200 MB upload takes longer than the default 30 s.
        timeout: 0,
        signal: opts.signal,
        onUploadProgress: (e) => {
          if (opts.onProgress && e.total) opts.onProgress(Math.min(1, e.loaded / e.total));
        },
      })
      .then((r) => r.data);
  },
  /** The generated "Fabric patterns" demo set. */
  sample: (workspace_id: string, name?: string) => {
    const fd = new FormData();
    if (name) fd.append('name', name);
    return api
      .post<ImageSource>(`/workspaces/${enc(workspace_id)}/image-sources/sample`, fd)
      .then((r) => r.data);
  },
  images: (id: string, opts: { label?: string; offset?: number; limit?: number } = {}) =>
    api
      .get<ImagePage>(`/image-sources/${enc(id)}/images`, {
        params: {
          ...(opts.label !== undefined ? { label: opts.label } : {}),
          offset: opts.offset ?? 0,
          limit: opts.limit ?? 48,
        },
      })
      .then((r) => r.data),
  startFeatures: (id: string) =>
    api
      .post<{ job_id: string; features: ImageFeatures }>(`/image-sources/${enc(id)}/features`)
      .then((r) => r.data),
  train: (id: string) =>
    api.post<ImageTrainResult>(`/image-sources/${enc(id)}/train`).then((r) => r.data),
  /** Images are data sources of kind `images`: the generic delete removes them. */
  remove: (id: string) => api.delete<void>(`/data-sources/${enc(id)}`).then((r) => r.data),
  /** Bytes of a thumbnail or photo, fetched with the bearer token. */
  blob: (path: string, signal?: AbortSignal) =>
    api.get<Blob>(path, { responseType: 'blob', signal }).then((r) => r.data),
};

/** A generic data source row that is an image source. */
export function isImageDataSource(d: Pick<DataSource, 'kind'>): boolean {
  return d.kind === 'images';
}

// ───────────────────────────────────────────────────────────── run results

export interface ImageExample {
  sha256: string;
  actual: string;
  predicted: string;
  confidence: number;
}

export interface ImageCell {
  actual: string;
  predicted: string;
  count: number;
  examples: ImageExample[];
}

export interface ImageResults {
  classes: string[];
  /** Rows are the actual class, columns the predicted one. */
  matrix: number[][];
  rows: number;
  accuracy: number;
  cells: ImageCell[];
  top_mistakes: ImageExample[];
  source_id: string | null;
  source_available: boolean;
}

export const imageResultsApi = {
  get: (run_id: string, trial_id: string) =>
    api
      .get<ImageResults>(`/runs/${enc(run_id)}/trials/${enc(trial_id)}/image-results`)
      .then((r) => r.data),
};

/** A run trained on photos: its snapshot carries the `image_features` block. */
export function imageRunInfo(
  snapshot: Record<string, unknown> | null | undefined,
): { source_id: string | null; classes: string[] } | null {
  const block = snapshot?.image_features;
  if (!block || typeof block !== 'object' || Array.isArray(block)) return null;
  const b = block as { source_id?: unknown; classes?: unknown };
  return {
    source_id: typeof b.source_id === 'string' ? b.source_id : null,
    classes: Array.isArray(b.classes) ? b.classes.filter((c): c is string => typeof c === 'string') : [],
  };
}

// ───────────────────────────────────────────────────────────────── predict

export interface ImagePrediction {
  index: number;
  prediction: string;
  probabilities?: Record<string, number>;
  name?: string;
  image_sha256?: string;
}

export interface ImagePredictResponse {
  predictions: ImagePrediction[];
  model?: import('./types').ModelIdentity | null;
  latency_ms: number;
  input_kind: 'image';
  request_id: string;
}

export const imagePredictApi = {
  /** Multipart: one `file` part per photo. */
  predict: (endpoint_slug: string, files: readonly File[]) => {
    const fd = new FormData();
    for (const f of files) fd.append('file', f, f.name);
    return api
      .post<ImagePredictResponse>(`/deployments/${enc(endpoint_slug)}/predict-image`, fd, {
        timeout: 120_000,
      })
      .then((r) => r.data);
  },
};
