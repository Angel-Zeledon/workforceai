/** `POST /pipeline-specs/:id/preflight`: what is wrong with a run before it trains. */
import { api } from './client';
import type { ModelSelection, PipelineSpecStep } from './types';

export interface PreflightFix {
  action: string;
  params: Record<string, unknown>;
}

/** `block`: the run is refused; `model`: that algorithm fails; `warning`: it runs. */
export type PreflightSeverity = 'block' | 'model' | 'warning';

export interface PreflightIssue {
  code: string;
  severity: PreflightSeverity;
  params: Record<string, unknown>;
  model_id?: string | null;
  step_id?: string | null;
  fixes: PreflightFix[];
  message?: string;
}

export interface PreflightResponse {
  status: 'ok' | 'unavailable';
  rows?: number | null;
  issues: PreflightIssue[];
  suitability: Record<string, PreflightIssue[]>;
}

export interface PreflightRequest {
  data_source_id?: string | null;
  steps?: PipelineSpecStep[];
  model_selection?: ModelSelection;
  suitability?: boolean;
}

export const preflightApi = {
  run: (specId: string, body: PreflightRequest) =>
    api.post<PreflightResponse>(`/pipeline-specs/${specId}/preflight`, body).then((r) => r.data),
};
