/**
 * Training jobs run from your own code on the workspace's compute agents, the
 * environments they run in, and the model packages they (or an import) make.
 *
 * Contract: `design-dltrain.md` ("API contract (fixed)"). Everything lives
 * under `/api/v1` like the rest of the client; uploads send the raw file as the
 * request body (no multipart), with the file name in the query.
 */
import { api } from '@/api/client';
import type { Pipeline } from '@/api/types';
import { fetchFile, saveBlob } from '@/api/downloads';

const enc = encodeURIComponent;

// ───────────────────────────────────────────────────────── environments

export type EnvironmentKind = 'pip' | 'conda' | 'image';
export const ENVIRONMENT_KINDS: readonly EnvironmentKind[] = ['pip', 'conda', 'image'];

export interface TrainingEnvironment {
  id: string;
  workspace_id: string;
  name: string;
  /** 1..n per name; a version never changes once made. */
  version: number;
  kind: EnvironmentKind;
  python_version: string | null;
  /** requirements.txt text (pip), environment.yml text (conda) or an image reference (image). */
  spec: string;
  gpu: boolean;
  description: string | null;
  spec_hash: string;
  archived_at: string | null;
  created_at: string;
  created_by: string | null;
  /** Jobs that use this version. */
  jobs_using: number;
  /** The newest image an agent built or pulled for this version. */
  latest_build?: EnvironmentBuild | null;
}

/** A container image a compute agent built, pulled or found locally for an environment version. */
export interface EnvironmentBuild {
  id: string;
  environment_id: string;
  agent_id: string | null;
  image_ref: string;
  /** sha256:<64 hex>. */
  image_digest: string;
  source: 'built' | 'pulled' | 'local';
  base_image: string | null;
  build_seconds: number | null;
  size_bytes: number | null;
  /** Where the agent pushed it (workspace registry) and the digest the registry reported. */
  registry_ref?: string | null;
  registry_digest?: string | null;
  use_count: number;
  created_at: string | null;
  last_used_at: string | null;
}

/** The image a training job's code ran in; null when it ran in a virtualenv. */
export interface TrainingJobImage {
  digest: string;
  ref: string | null;
  source: 'built' | 'pulled' | 'local' | null;
}

export interface TrainingEnvironmentCreate {
  name: string;
  kind: EnvironmentKind;
  spec: string;
  python_version?: string;
  gpu?: boolean;
  description?: string;
}

// ───────────────────────────────────────────────────────── code bundles

export interface TrainingCodeBundle {
  id: string;
  filename: string;
  sha256: string;
  size_bytes: number;
  file_count: number;
  created_at: string;
}

/** Largest folder upload the server takes (zip or tar.gz). */
export const MAX_CODE_BUNDLE_BYTES = 200 * 1024 * 1024;

// ───────────────────────────────────────────────────────── training jobs

export type TrainingJobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export const TRAINING_JOB_STATUSES: readonly TrainingJobStatus[] = [
  'queued',
  'running',
  'succeeded',
  'failed',
  'cancelled',
];
/** Statuses a job does not leave. */
export const FINISHED_STATUSES: ReadonlySet<string> = new Set(['succeeded', 'failed', 'cancelled']);

export type TrainingJobSource =
  | { kind: 'git'; repository_id: string; ref: string; subdir?: string | null }
  | { kind: 'upload'; bundle_id: string; subdir?: string | null };

export type TrainingInputKind = 'dataset' | 'data_source';

export interface TrainingInput {
  /** File name the code reads: `$MLFLOW_INPUT_DIR/<name>.csv`. */
  name: string;
  kind: TrainingInputKind;
  id: string;
}

export type HyperparameterValue = string | number | boolean;

export interface TrainingResources {
  cpu: number | null;
  memory_gb: number | null;
  gpu_count: number;
  gpu_type: string | null;
}

export type DistributionKind = 'none' | 'torchrun';

export interface TrainingDistribution {
  kind: DistributionKind;
  nodes: number;
  processes_per_node: number;
  master_port: number;
}

export interface TrainingJobEnvironmentRef {
  id: string;
  name: string;
  version: number;
  kind: EnvironmentKind;
  gpu: boolean;
}

export interface TrainingJobNode {
  rank: number;
  job_id: string;
  agent_id: string | null;
  agent_name: string | null;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  exit_code: number | null;
}

export interface TrainingJob {
  id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  status: TrainingJobStatus;
  source: TrainingJobSource;
  command: string;
  environment: TrainingJobEnvironmentRef | null;
  inputs: TrainingInput[];
  hyperparameters: Record<string, HyperparameterValue>;
  env: Record<string, string>;
  connection_ids: string[];
  resources: TrainingResources;
  distribution: TrainingDistribution;
  agent_ids: string[];
  /** Managed compute: the pool, spot use and checkpoints (absent on bring-your-own agents). */
  compute?: TrainingCompute | null;
  /** Times a node was preempted and the job resumed (does not use retries). */
  preemptions?: number;
  /** The latest checkpoint the job saved (resume after a preemption). */
  checkpoint?: { size_bytes: number | null; at: string | null; attempt: number | null } | null;
  max_retries: number;
  attempt: number;
  timeout_seconds: number;
  tracking_run_id: string | null;
  image?: TrainingJobImage | null;
  register: { name: string; description?: string | null } | null;
  package_id: string | null;
  registered_model_id: string | null;
  registered_model_version: number | null;
  gpu_hours: number;
  error_code: string | null;
  error: string | null;
  retry_of: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  created_by: string | null;
  nodes: TrainingJobNode[];
}

export interface TrainingCompute {
  pool_id?: string;
  spot?: 'never' | 'prefer' | 'require';
  checkpoint?: { enabled?: boolean; interval_seconds?: number };
}

/** Body of `POST /workspaces/{ws}/training-jobs`. */
export interface TrainingJobCreate {
  project_id: string;
  name: string;
  source: TrainingJobSource;
  command: string;
  environment_id?: string;
  inputs?: TrainingInput[];
  hyperparameters?: Record<string, HyperparameterValue>;
  env?: Record<string, string>;
  connection_ids?: string[];
  resources?: Partial<TrainingResources>;
  distribution?: Partial<TrainingDistribution> & { kind: DistributionKind };
  /** Left out: the scheduler picks online agents that match `resources` (one per node). */
  agent_ids?: string[];
  /** Run on a compute pool instead of agents (`pool_id`, or `spot` to let the server pick). */
  compute?: TrainingCompute;
  /** 0..5, default 0. */
  max_retries?: number;
  /** 1..10080, default 240. */
  timeout_minutes?: number;
  register?: { name: string; description?: string };
}

export type LogStream = 'stdout' | 'stderr' | 'system';

export interface TrainingLogLine {
  seq: number;
  node: number;
  stream: LogStream;
  text: string;
  at: string;
}

export interface TrainingLogs {
  lines: TrainingLogLine[];
  /** Cursor for the next call (`after`). */
  next: number;
  /** True once the job has finished and every line was sent. */
  done: boolean;
}

// ───────────────────────────────────────────────────────── model packages

export type PackageFlavor =
  | 'sklearn'
  | 'xgboost'
  | 'lightgbm'
  | 'catboost'
  | 'pytorch'
  | 'tensorflow'
  | 'transformers'
  | 'onnx'
  | 'python_function';

export const PACKAGE_FLAVORS: readonly PackageFlavor[] = [
  'sklearn',
  'xgboost',
  'lightgbm',
  'catboost',
  'pytorch',
  'tensorflow',
  'transformers',
  'onnx',
  'python_function',
];

export interface SignatureField {
  name: string;
  type: string;
  shape?: number[] | null;
}

export interface PackageSignature {
  inputs: SignatureField[];
  outputs: SignatureField[];
}

export type ServingStatus = 'off' | 'starting' | 'ready' | 'failed';

export interface PackageServing {
  status: ServingStatus;
  agent_id: string | null;
  agent_name: string | null;
  gpu: boolean;
  job_id: string | null;
  error: string | null;
}

export interface ModelPackage {
  id: string;
  workspace_id: string;
  name: string;
  flavor: PackageFlavor;
  framework: string | null;
  framework_version: string | null;
  signature: PackageSignature | null;
  files: { path: string; size: number }[];
  size_bytes: number;
  sha256: string;
  gpu: boolean;
  environment_id: string | null;
  origin: 'training_job' | 'import';
  training_job_id: string | null;
  registered_model_id: string | null;
  registered_model_version: number | null;
  server_model_id: string | null;
  serving: PackageServing;
  created_at: string;
  created_by: string | null;
}

export interface PackageImportParams {
  name: string;
  /** Left out for a package archive that carries its own manifest. */
  flavor?: PackageFlavor;
  filename: string;
  register?: boolean;
  /** JSON text of `{inputs: [...], outputs: [...]}`. */
  signature?: string;
  gpu?: boolean;
  /** An active environment of the workspace to serve the package in. */
  environment_id?: string;
}

export interface PackagePrediction {
  predictions: unknown[];
  agent_id: string;
  latency_ms: number;
}

/** The most rows one test prediction takes. */
export const MAX_PREDICT_ROWS = 1000;

export interface PackageBatch {
  job_id: string;
  status: string;
  rows: number | null;
  created_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface ServerModelBody {
  name?: string;
  input_columns?: string[];
  classes?: string[];
  task?: string;
}

// ───────────────────────────────────────────────────────── calls

/** Raw file body (no multipart); big files take longer than the default 30 s. */
const RAW = { headers: { 'Content-Type': 'application/octet-stream' }, timeout: 0 } as const;

export const trainingEnvironmentsApi = {
  list: (ws: string, includeArchived = false) =>
    api
      .get<TrainingEnvironment[]>(`/workspaces/${enc(ws)}/training-environments`, {
        params: { include_archived: includeArchived },
      })
      .then((r) => r.data),
  /** Same name and spec as the latest version: that version comes back, no new one is made. */
  create: (ws: string, body: TrainingEnvironmentCreate) =>
    api.post<TrainingEnvironment>(`/workspaces/${enc(ws)}/training-environments`, body).then((r) => r.data),
  get: (id: string) => api.get<TrainingEnvironment>(`/training-environments/${enc(id)}`).then((r) => r.data),
  archive: (id: string) => api.delete<void>(`/training-environments/${enc(id)}`).then(() => undefined),
  builds: (id: string) =>
    api.get<EnvironmentBuild[]>(`/training-environments/${enc(id)}/builds`).then((r) => r.data),
};

/** The workspace's optional image registry; the password is write-only. */
export interface TrainingRegistry {
  configured: boolean;
  url?: string;
  username?: string;
  has_password?: boolean;
  /** Last characters of the stored password, enough to recognise it. */
  password_hint?: string | null;
  updated_at?: string | null;
}

export interface TrainingRegistryInput {
  url: string;
  username: string;
  /** Leave out to keep the stored password. */
  password?: string;
}

export const trainingRegistryApi = {
  get: (ws: string) => api.get<TrainingRegistry>(`/workspaces/${enc(ws)}/training-registry`).then((r) => r.data),
  set: (ws: string, body: TrainingRegistryInput) =>
    api.put<TrainingRegistry>(`/workspaces/${enc(ws)}/training-registry`, body).then((r) => r.data),
  remove: (ws: string) => api.delete<void>(`/workspaces/${enc(ws)}/training-registry`).then(() => undefined),
};

export const trainingCodeApi = {
  /** Upload a folder as a zip or tar.gz. */
  upload: (ws: string, file: File) =>
    api
      .put<TrainingCodeBundle>(`/workspaces/${enc(ws)}/training-code`, file, {
        ...RAW,
        params: { filename: file.name },
      })
      .then((r) => r.data),
};

export const trainingJobsApi = {
  list: (ws: string, opts: { project_id?: string; status?: string; limit?: number } = {}) =>
    api
      .get<TrainingJob[]>(`/workspaces/${enc(ws)}/training-jobs`, {
        params: {
          project_id: opts.project_id || undefined,
          status: opts.status || undefined,
          limit: opts.limit ?? 100,
        },
      })
      .then((r) => r.data),
  create: (ws: string, body: TrainingJobCreate) =>
    api.post<TrainingJob>(`/workspaces/${enc(ws)}/training-jobs`, body).then((r) => r.data),
  get: (id: string) => api.get<TrainingJob>(`/training-jobs/${enc(id)}`).then((r) => r.data),
  logs: (id: string, after = 0, limit = 500) =>
    api
      .get<TrainingLogs>(`/training-jobs/${enc(id)}/logs`, { params: { after, limit } })
      .then((r) => r.data),
  cancel: (id: string) => api.post<TrainingJob>(`/training-jobs/${enc(id)}/cancel`).then((r) => r.data),
  /** Same spec again as a new job (`retry_of` = this one). */
  retry: (id: string) => api.post<TrainingJob>(`/training-jobs/${enc(id)}/retry`).then((r) => r.data),
};

/** API path of a batch's CSV (for `fetchFile`). */
export function packageBatchDownloadPath(jobId: string): string {
  return `/package-batches/${enc(jobId)}/download`;
}

export const modelPackagesApi = {
  list: (ws: string) => api.get<ModelPackage[]>(`/workspaces/${enc(ws)}/model-packages`).then((r) => r.data),
  get: (id: string) => api.get<ModelPackage>(`/model-packages/${enc(id)}`).then((r) => r.data),
  /** Import a model trained elsewhere: one model file or a .zip / .tar.gz folder. */
  import: (ws: string, file: File, params: PackageImportParams) =>
    api
      .post<ModelPackage>(`/workspaces/${enc(ws)}/model-packages/import`, file, {
        ...RAW,
        params: {
          name: params.name,
          flavor: params.flavor || undefined,
          filename: params.filename,
          register: params.register ?? true,
          signature: params.signature || undefined,
          gpu: params.gpu ?? false,
          environment_id: params.environment_id || undefined,
        },
      })
      .then((r) => r.data),
  serve: (id: string, body: { agent_id?: string; gpu?: boolean; environment_id?: string }) =>
    api.post<ModelPackage>(`/model-packages/${enc(id)}/serve`, body).then((r) => r.data),
  stop: (id: string) => api.post<ModelPackage>(`/model-packages/${enc(id)}/stop`).then((r) => r.data),
  /** Delete the package, its file and its registry version (refused while served or deployed). */
  remove: (id: string) => api.delete(`/model-packages/${enc(id)}`).then(() => undefined),
  predict: (id: string, rows: Record<string, unknown>[]) =>
    api.post<PackagePrediction>(`/model-packages/${enc(id)}/predict`, { rows }).then((r) => r.data),
  batch: (id: string, body: { input: { kind: TrainingInputKind; id: string }; agent_id?: string }) =>
    api
      .post<{ job_id: string; status: string }>(`/model-packages/${enc(id)}/batch`, body)
      .then((r) => r.data),
  batches: (id: string) =>
    api.get<PackageBatch[]>(`/model-packages/${enc(id)}/batches`).then((r) => r.data),
  /** Fetch a batch's CSV with the session and hand it to the browser. */
  downloadBatch: async (jobId: string, filename: string): Promise<void> => {
    const { blob } = await fetchFile(packageBatchDownloadPath(jobId));
    saveBlob(blob, filename);
  },
  /** ONNX flavor only: a copy the server itself serves, deployable like any model. */
  serverModel: (id: string, body: ServerModelBody = {}) =>
    api.post<Pipeline>(`/model-packages/${enc(id)}/server-model`, body).then((r) => r.data),
};
