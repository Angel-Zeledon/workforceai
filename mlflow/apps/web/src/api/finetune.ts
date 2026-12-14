/** Foundation model catalog and fine-tuning jobs. */

import { api } from '@/api/client';

export type CommercialUse = 'yes' | 'conditions' | 'no';
export type FineTuneMode = 'classification' | 'ner' | 'llm_lora' | 'llm_qlora' | 'hosted';

export interface FoundationModel {
  slug: string;
  hub_id: string;
  name: string;
  kind: 'classifier' | 'ner' | 'embedding' | 'llm' | 'vision';
  params_m: number;
  size_gb: number;
  license: string;
  license_url: string;
  commercial_use: CommercialUse;
  non_commercial: boolean;
  gated: boolean;
  tasks: string[];
  languages: string[];
  context: number | null;
  vram_infer_gb: number;
  vram_finetune_gb: Record<string, number>;
  finetune_modes: FineTuneMode[];
  note: string;
  source_url: string;
  license_checked_at: string;
}

export interface FineTuneAgent {
  id: string;
  name: string;
  status: 'online' | 'offline' | 'revoked';
  gpus: { name: string; memory_gb: number | null }[];
}

export interface FineTuneConfig {
  enabled: boolean;
  jobs_this_month: number;
  max_jobs_per_month: number | null;
  max_rows: number;
  min_rows: number;
  max_active: number;
  modes: FineTuneMode[];
  hyperparameters: Record<string, { default: number; min: number; max: number }>;
  llm_defaults: Record<string, number>;
  agents: FineTuneAgent[];
  providers: { id: string; name: string; kind: string }[];
}

export interface FineTuneJob {
  id: string;
  workspace_id: string;
  name: string;
  mode: FineTuneMode;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  base_model: string;
  catalog_slug: string | null;
  license: { license?: string; commercial_use?: CommercialUse; license_url?: string };
  data_source_id: string | null;
  train_rows: number;
  progress: number;
  agent_id: string | null;
  provider_id: string | null;
  provider_model: string | null;
  registered_model_id: string | null;
  registered_version_id: string | null;
  error_code: string | null;
  error_params: Record<string, unknown>;
  base_metrics: Record<string, number> | null;
  tuned_metrics: Record<string, number> | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  config?: Record<string, unknown>;
  history?: { step?: number; epoch?: number; loss?: number; eval_loss?: number; progress?: number }[];
  artifact_uri?: string | null;
}

export interface MetricComparison {
  metric: string;
  base: number;
  tuned: number;
  delta: number;
  higher_is_better: boolean;
  improved: boolean;
}

export interface FineTuneComparison {
  job_id: string;
  status: string;
  base_model: string;
  tuned_model: string | null;
  metrics: MetricComparison[];
  verdict: 'better' | 'mixed' | 'worse' | 'none';
  samples: { input: string; expected: string; base: string; tuned: string }[];
  eval_run_id: string | null;
}

export interface CatalogFilters {
  kind?: string;
  q?: string;
  commercial_only?: boolean;
  finetunable?: boolean;
}

export interface CreateJobBody {
  mode: FineTuneMode;
  base_model: string;
  data_source_id: string;
  name?: string;
  config: Record<string, unknown>;
  agent_id?: string | null;
  provider_id?: string | null;
  register_as?: string | null;
  acknowledge_license?: boolean;
}

export interface HubLookup {
  hub_id?: string;
  name?: string;
  license?: string;
  license_url?: string;
  commercial_use: CommercialUse;
  non_commercial: boolean;
  gated?: boolean;
  in_catalog: boolean;
}

export interface DeployJobBody {
  endpoint_name: string;
  base_url?: string;
  api_key?: string;
  server_kind?: string;
}

export interface EvaluateJobBody {
  base_endpoint: string;
  tuned_endpoint: string;
  checks?: Array<Record<string, unknown>>;
}

export const finetuneApi = {
  lookup: (ws: string, hubId: string) =>
    api
      .get<HubLookup>(`/workspaces/${ws}/foundation-models/lookup`, { params: { hub_id: hubId } })
      .then((r) => r.data),
  deployJob: (id: string, body: DeployJobBody) =>
    api.post<{ endpoint: { id?: string; name?: string }; provider_id: string }>(`/finetune/jobs/${id}/deploy`, body).then((r) => r.data),
  evaluateJob: (id: string, body: EvaluateJobBody) =>
    api.post<{ eval_run_id: string; set_id: string; rows: number }>(`/finetune/jobs/${id}/evaluate`, body).then((r) => r.data),
  models: (ws: string, f: CatalogFilters = {}) =>
    api
      .get<{ items: FoundationModel[]; total: number; checked_at: string }>(
        `/workspaces/${ws}/foundation-models`,
        { params: f },
      )
      .then((r) => r.data),
  importModel: (ws: string, body: { model: string; name?: string; acknowledge_license?: boolean }) =>
    api.post(`/workspaces/${ws}/foundation-models/import`, body).then((r) => r.data),
  deployModel: (
    ws: string,
    slug: string,
    body: {
      target: 'gateway' | 'agent';
      endpoint_name?: string;
      base_url?: string;
      agent_id?: string;
      acknowledge_license?: boolean;
    },
  ) => api.post(`/workspaces/${ws}/foundation-models/${slug}/deploy`, body).then((r) => r.data),
  config: (ws: string) => api.get<FineTuneConfig>(`/workspaces/${ws}/finetune/config`).then((r) => r.data),
  jobs: (ws: string) =>
    api.get<{ items: FineTuneJob[] }>(`/workspaces/${ws}/finetune/jobs`).then((r) => r.data.items),
  job: (id: string) => api.get<FineTuneJob>(`/finetune/jobs/${id}`).then((r) => r.data),
  create: (ws: string, body: CreateJobBody) =>
    api.post<FineTuneJob>(`/workspaces/${ws}/finetune/jobs`, body).then((r) => r.data),
  cancel: (id: string) => api.post<FineTuneJob>(`/finetune/jobs/${id}/cancel`).then((r) => r.data),
  refresh: (id: string) => api.post<FineTuneJob>(`/finetune/jobs/${id}/refresh`).then((r) => r.data),
  remove: (id: string) => api.delete(`/finetune/jobs/${id}`).then(() => undefined),
  compare: (id: string) => api.get<FineTuneComparison>(`/finetune/jobs/${id}/compare`).then((r) => r.data),
  register: (id: string, name: string) =>
    api.post(`/finetune/jobs/${id}/register`, { name }).then((r) => r.data),
};
