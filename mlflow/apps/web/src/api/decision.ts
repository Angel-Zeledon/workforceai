/** Decision optimizer: the saved value of each outcome and chosen threshold of a yes/no model. */
import { api } from '@/api/client';

export interface DecisionValuesBody {
  cases: number;
  value: number;
  act_cost: number;
  miss_cost: number;
  tn_value: number;
  success_pct: number;
  /** `null`: no limit. */
  capacity: number | null;
}

export interface DecisionSummary {
  n_pos: number;
  n_neg: number;
  prevalence: number;
  threshold: number;
  net: number;
  share: number;
  contacts: number;
  people: { tp: number; fn: number; fp: number; tn: number };
  of_100_contacted_real: number | null;
  of_100_real_reached: number;
  nothing: number;
  everyone: number;
  everyone_fits_capacity: boolean;
  recommended: { threshold: number; net: number };
  capacity_binding: boolean;
  rows_scored: number;
  rows_total: number;
}

/** `GET /runs/:id/trials/:id/decision`. */
export interface SavedDecision {
  saved: boolean;
  trial_id?: string;
  positive_class?: string;
  currency?: string;
  threshold?: number;
  values?: Partial<DecisionValuesBody>;
  summary?: DecisionSummary;
  updated_at?: string;
}

const url = (runId: string, trialId: string) => `/runs/${runId}/trials/${trialId}/decision`;

export const decisionApi = {
  get: (runId: string, trialId: string) => api.get<SavedDecision>(url(runId, trialId)).then((r) => r.data),
  save: (runId: string, trialId: string, body: { currency: string; values: DecisionValuesBody; threshold?: number }) =>
    api.put<SavedDecision>(url(runId, trialId), body).then((r) => r.data),
  remove: (runId: string, trialId: string) => api.delete(url(runId, trialId)).then(() => undefined),
  /** Opt a deployment in or out of the yes/no `decision` in its predictions. */
  setDeployment: (deploymentId: string, enabled: boolean) =>
    api
      .put<{ enabled: boolean; decision_rule: { positive_class: string; threshold: number } | null }>(
        `/deployments/${deploymentId}/decision`,
        { enabled },
      )
      .then((r) => r.data),
};
