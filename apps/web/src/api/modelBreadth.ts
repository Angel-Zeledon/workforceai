/** Custom metrics, own estimators, neural networks, vision fine-tuning, bias mitigation (services/api `api/model_metrics.py`). */

import { api } from './client';

export interface ModelMetric {
  id: string;
  name: string;
  kind: 'expression' | 'python';
  expression: string | null;
  entrypoint: string | null;
  greater_is_better: boolean;
  task: 'classification' | 'regression' | 'any';
  version: number;
  last_check: { ok?: boolean; error?: string | null } | null;
}

export interface NeuralStatus {
  available: boolean;
  torch: boolean;
  keras: boolean;
  gpu_image: boolean;
  install_hint?: string | null;
}

export interface CustomEstimator {
  id: string;
  name: string;
  task: string;
  entrypoint: string;
  last_check: { ok?: boolean; error?: string | null } | null;
}

export interface VisionModel {
  slug: string;
  task: 'classification' | 'detection';
  name: string;
  license: string;
  weights_license: string;
  commercial_use: 'yes' | 'conditions';
  requires_ack: boolean;
  license_url: string;
}

export interface VisionFinetune {
  id: string;
  name: string;
  task: string;
  base_model_name: string;
  status: string;
  metrics: Record<string, number> | null;
}

export interface MitigationResult {
  id: string;
  method: string;
  column: string;
  criterion: string | null;
  before: { groups: Record<string, unknown>[]; disparity: Record<string, number | null> };
  after: { groups: Record<string, unknown>[]; disparity: Record<string, number | null> };
  warnings: string[];
  new_trial_id: string | null;
}

export const modelBreadthApi = {
  startFinetune: (ws: string, body: Record<string, unknown>) =>
    api.post<VisionFinetune>(`/workspaces/${ws}/vision-finetunes`, body).then((r) => r.data),
  mitigate: (runId: string, trialId: string, body: Record<string, unknown>) =>
    api.post<MitigationResult>(`/runs/${runId}/trials/${trialId}/fairness/mitigation`, body).then((r) => r.data),
  mitigations: (runId: string, trialId: string) =>
    api.get<{ items: MitigationResult[] }>(`/runs/${runId}/trials/${trialId}/fairness/mitigation`).then((r) => r.data),
  metrics: (ws: string) => api.get<{ items: ModelMetric[] }>(`/workspaces/${ws}/model-metrics`).then((r) => r.data.items),
  createMetric: (ws: string, body: Partial<ModelMetric>) =>
    api.post<ModelMetric>(`/workspaces/${ws}/model-metrics`, body).then((r) => r.data),
  archiveMetric: (id: string) => api.delete<void>(`/model-metrics/${id}`).then((r) => r.data),
  previewMetric: (ws: string, body: { expression: string; y_true: number[]; y_pred: number[] }) =>
    api.post<{ value: number | null }>(`/workspaces/${ws}/model-metrics/preview`, body).then((r) => r.data.value),
  neural: (ws: string) => api.get<NeuralStatus>(`/workspaces/${ws}/neural-networks`).then((r) => r.data),
  estimators: (ws: string) =>
    api.get<{ items: CustomEstimator[] }>(`/workspaces/${ws}/custom-estimators`).then((r) => r.data.items),
  visionModels: (ws: string) =>
    api.get<{ items: VisionModel[] }>(`/workspaces/${ws}/vision-finetune/models`).then((r) => r.data.items),
  finetunes: (ws: string) =>
    api.get<{ items: VisionFinetune[] }>(`/workspaces/${ws}/vision-finetunes`).then((r) => r.data.items),
};
