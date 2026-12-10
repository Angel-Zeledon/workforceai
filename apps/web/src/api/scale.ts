/** Data at scale: large datasets stored as partitioned Parquet (`/scale-datasets`, `/data-sources/:id/scale`). */
import { api } from './client';

export interface ScaleMemory {
  estimated_memory_bytes: number;
  memory_budget_bytes: number;
  fits_in_memory: boolean;
  row_bytes: number;
}

export type ScaleStatus = 'queued' | 'running' | 'ready' | 'failed';

export interface ScaleDataset {
  id: string;
  data_source_id: string | null;
  origin: 'extract' | 'recipe' | 'batch_output';
  status: ScaleStatus;
  rows: number;
  columns: number;
  partitions: number;
  size_bytes: number;
  truncated: boolean;
  progress: { rows?: number; partitions?: number } | null;
  error: { code: string; message: string; params?: Record<string, unknown> } | null;
  memory: ScaleMemory | null;
}

export interface ScaleSource {
  data_source_id: string;
  kind: string;
  can_prepare: boolean;
  supports_pushdown: boolean;
  active: ScaleDataset | null;
  copies: ScaleDataset[];
  max_rows: number;
  memory_budget_bytes: number;
}

export interface ScaleLimits {
  max_rows: number;
  max_batch_rows: number;
  partition_rows: number;
  batch_partition_rows: number;
  automl_sample_rows: number;
  memory_budget_bytes: number;
  engines: { name: string; available: boolean; extra: string }[];
  backends: { name: string; available: boolean; detail: string }[];
}

export interface ScaleSamplePlan {
  strategy: string;
  total_rows: number;
  sample_rows: number;
  classes?: { value: string | number | null; rows: number; pct: number; sample_rows: number; sample_pct: number }[];
}

export interface ScaleRunInfo {
  large_data: boolean;
  sample?: { strategy: string; sample_rows: number; total_rows: number; dataset_id: string };
  full_data_models?: { model_id: string; method: string; available: boolean }[];
}

export interface ScalePartition {
  id: string;
  index: number;
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  rows: number;
  attempts: number;
  error: { code: string } | null;
}

export interface ScaleBatchProgress {
  batch_id: string;
  status: string;
  progress: { partitions: number; succeeded: number; failed: number; running: number; queued: number; rows: number; rows_scored: number; pct: number };
  partitions: ScalePartition[];
  output_dataset_id: string | null;
}

export const scaleApi = {
  limits: (workspaceId: string) =>
    api.get<ScaleLimits>(`/workspaces/${workspaceId}/scale/limits`).then((r) => r.data),
  source: (dataSourceId: string) =>
    api.get<ScaleSource>(`/data-sources/${dataSourceId}/scale`).then((r) => r.data),
  materialize: (dataSourceId: string, onCap: 'fail' | 'truncate') =>
    api
      .post<ScaleDataset>(`/data-sources/${dataSourceId}/scale/materialize`, { on_cap: onCap })
      .then((r) => r.data),
  dataset: (id: string) => api.get<ScaleDataset>(`/scale-datasets/${id}`).then((r) => r.data),
  remove: (id: string) => api.delete(`/scale-datasets/${id}`).then(() => undefined),
  samplePreview: (id: string, body: { rows?: number; task?: string; target?: string; strategy?: string }) =>
    api.post<ScaleSamplePlan>(`/scale-datasets/${id}/sample-preview`, body).then((r) => r.data),
  run: (runId: string) => api.get<ScaleRunInfo>(`/runs/${runId}/scale`).then((r) => r.data),
  fullFit: (runId: string, trialId: string) =>
    api.post<{ status: string }>(`/runs/${runId}/trials/${trialId}/full-fit`, {}).then((r) => r.data),
  batch: (deploymentId: string, body: { scale_dataset_id?: string; data_source_id?: string; backend?: string }) =>
    api.post<{ id: string }>(`/deployments/${deploymentId}/batch/partitioned`, body).then((r) => r.data),
  partitions: (batchId: string) =>
    api.get<ScaleBatchProgress>(`/batch-jobs/${batchId}/partitions`).then((r) => r.data),
  resume: (batchId: string) => api.post(`/batch-jobs/${batchId}/resume`).then((r) => r.data),
};

export const scaleKeys = {
  source: (id: string) => ['scale', 'source', id] as const,
  dataset: (id: string) => ['scale', 'dataset', id] as const,
  run: (id: string) => ['scale', 'run', id] as const,
  batch: (id: string) => ['scale', 'batch', id] as const,
  limits: (ws: string) => ['scale', 'limits', ws] as const,
};
