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
  /** Shown name; the server falls back to `name`. */
  display_name?: string;
  description?: string | null;
  task: string;
  entrypoint: string;
  environment_id?: string | null;
  default_params?: Record<string, string | number | boolean | null>;
  last_check: { ok?: boolean; error?: string | null } | null;
}

export interface EstimatorWrite {
  name: string;
  display_name?: string;
  task: 'classification' | 'regression';
  /** `package.module:ClassName`, imported on the compute agent, never on the server. */
  entrypoint: string;
  environment_id?: string;
  default_params?: Record<string, string | number | boolean | null>;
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
  source_url?: string;
  license_checked_at?: string;
  /** Millions of parameters. */
  params_m?: number;
  /** `pretrained` or `scratch` (random initial weights). */
  weights?: 'pretrained' | 'scratch';
  vram_gb?: number;
  note?: string;
}

export interface VisionHyper {
  default: number;
  min: number;
  max: number;
}

export interface VisionCatalog {
  items: VisionModel[];
  checked_at: string;
  /** Per task: epochs, batch_size, learning_rate, image_size, val_fraction, seed. */
  hyperparameters: Record<string, Record<string, VisionHyper>>;
  /** Fine-tunings that may run at once. */
  max_active: number;
}

export interface VisionProgress {
  epoch: number;
  loss?: number;
  val_accuracy?: number;
  val_f1_macro?: number;
  val_loss?: number;
}

export interface VisionFinetune {
  id: string;
  name: string;
  task: string;
  base_model: string;
  base_model_name: string;
  license: string | null;
  weights_license: string | null;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | string;
  training_job_id: string | null;
  metrics: Record<string, number> | null;
  error_code: string | null;
  error: string | null;
  created_at: string | null;
  updated_at: string | null;
  /** Only on the detail read. */
  config?: Record<string, number> | null;
  progress?: VisionProgress[];
}

export interface MitigationGroup {
  group: string;
  n: number;
  selection_rate: number | null;
  tpr: number | null;
  fpr: number | null;
  accuracy: number | null;
}

export interface MitigationSide {
  rows: number;
  accuracy: number | null;
  selection_rate: number | null;
  groups: MitigationGroup[];
  selection_gap: number | null;
  tpr_gap: number | null;
  fpr_gap: number | null;
}

export interface MitigationResult {
  id: string;
  trial_id?: string;
  method: 'reweighing' | 'threshold_optimizer';
  column: string;
  criterion: 'demographic_parity' | 'equal_opportunity' | null;
  positive_class?: string;
  before: MitigationSide;
  after: MitigationSide;
  /** Codes: `mitigation_uses_protected_attribute`, `mitigation_small_holdout`, `mitigation_column_not_input`. */
  warnings: string[];
  /** True when the gap that the goal targets got smaller. */
  improved?: boolean | null;
  new_trial_id: string | null;
  thresholds?: Record<string, number>;
  default_threshold?: number | null;
  weights?: Array<{ group: string; label: string; rows: number; weight: number }>;
}

/** One earlier attempt, as listed (open it for the numbers). */
export interface MitigationBrief {
  id: string;
  method: string;
  criterion: string | null;
  column: string | null;
  new_trial_id: string | null;
  improved: boolean | null;
  created_at: string | null;
}

export interface MitigationCandidate {
  column: string;
  kind: 'numeric' | 'categorical';
  n_unique: number;
  /** Looks like a sensitive attribute (sex, age, race...). */
  suggested: boolean;
  is_age: boolean;
}

export interface MitigationOptions {
  /** Only yes/no classifiers. */
  supported: boolean;
  methods: string[];
  criteria: string[];
  classes: string[];
  default_positive_class: string | null;
  candidates: MitigationCandidate[];
  items: MitigationBrief[];
  is_mitigated: boolean;
}

export const modelBreadthApi = {
  startFinetune: (ws: string, body: Record<string, unknown>) =>
    api.post<VisionFinetune>(`/workspaces/${ws}/vision-finetunes`, body).then((r) => r.data),
  mitigate: (runId: string, trialId: string, body: Record<string, unknown>) =>
    api.post<MitigationResult>(`/runs/${runId}/trials/${trialId}/fairness/mitigation`, body).then((r) => r.data),
  mitigations: (runId: string, trialId: string) =>
    api.get<MitigationOptions>(`/runs/${runId}/trials/${trialId}/fairness/mitigation`).then((r) => r.data),
  mitigation: (id: string) => api.get<MitigationResult>(`/fairness-mitigations/${encodeURIComponent(id)}`).then((r) => r.data),
  metrics: (ws: string) => api.get<{ items: ModelMetric[] }>(`/workspaces/${ws}/model-metrics`).then((r) => r.data.items),
  createMetric: (ws: string, body: Partial<ModelMetric>) =>
    api.post<ModelMetric>(`/workspaces/${ws}/model-metrics`, body).then((r) => r.data),
  archiveMetric: (id: string) => api.delete<void>(`/model-metrics/${id}`).then((r) => r.data),
  previewMetric: (ws: string, body: { expression: string; y_true: number[]; y_pred: number[] }) =>
    api.post<{ value: number | null }>(`/workspaces/${ws}/model-metrics/preview`, body).then((r) => r.data.value),
  neural: (ws: string) => api.get<NeuralStatus>(`/workspaces/${ws}/neural-networks`).then((r) => r.data),
  estimators: (ws: string) =>
    api.get<{ items: CustomEstimator[] }>(`/workspaces/${ws}/custom-estimators`).then((r) => r.data.items),
  createEstimator: (ws: string, body: EstimatorWrite) =>
    api.post<CustomEstimator>(`/workspaces/${ws}/custom-estimators`, body).then((r) => r.data),
  archiveEstimator: (id: string) => api.delete<void>(`/custom-estimators/${encodeURIComponent(id)}`).then((r) => r.data),
  /** Queues a short training job on a compute agent: import the class, fit a tiny table, predict. */
  checkEstimator: (id: string, body: { agent_id?: string } = {}) =>
    api.post<{ training_job_id: string }>(`/custom-estimators/${encodeURIComponent(id)}/check`, body).then((r) => r.data),
  visionModels: (ws: string) =>
    api.get<{ items: VisionModel[] }>(`/workspaces/${ws}/vision-finetune/models`).then((r) => r.data.items),
  visionCatalog: (ws: string) => api.get<VisionCatalog>(`/workspaces/${ws}/vision-finetune/models`).then((r) => r.data),
  finetune: (id: string) => api.get<VisionFinetune>(`/vision-finetunes/${encodeURIComponent(id)}`).then((r) => r.data),
  cancelFinetune: (id: string) =>
    api.post<VisionFinetune>(`/vision-finetunes/${encodeURIComponent(id)}/cancel`).then((r) => r.data),
  finetunes: (ws: string) =>
    api.get<{ items: VisionFinetune[] }>(`/workspaces/${ws}/vision-finetunes`).then((r) => r.data.items),
};
