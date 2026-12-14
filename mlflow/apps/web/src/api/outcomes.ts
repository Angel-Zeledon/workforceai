/** Real outcomes by business id, and how each scored list really did. */
import { api } from '@/api/client';

export interface OutcomeItem {
  id: string;
  value: string | number | boolean;
  /** ISO 8601; default: now. */
  observed_at?: string;
}

export interface OutcomeGroup {
  n: number;
  with_outcome: number;
  positive: number;
  /** Share of the positive class among the outcomes; `null` without a positive class. */
  rate: number | null;
}

export interface OutcomeList {
  source: 'batch' | 'schedule';
  source_id: string;
  scored_at: string;
  scored: number;
  with_outcome: number;
  accuracy: number | null;
  mae: number | null;
  /** Only for lists with a yes/no decision. */
  groups: { acted: OutcomeGroup; not_acted: OutcomeGroup; control: OutcomeGroup } | null;
}

export interface OutcomeResults {
  window_days: number;
  positive_class: string | null;
  has_outcomes: boolean;
  lists: OutcomeList[];
}

export interface OutcomeIngest {
  accepted: number;
  matched: number;
  unknown_ids: string[];
}

/** The most outcomes the API takes per call. */
export const OUTCOMES_PER_CALL = 10_000;

export const outcomesApi = {
  list: (deploymentId: string, windowDays?: number) =>
    api
      .get<OutcomeResults>(`/deployments/${encodeURIComponent(deploymentId)}/outcomes`, {
        params: windowDays ? { window_days: windowDays } : {},
      })
      .then((r) => r.data),
  send: (deploymentId: string, outcomes: OutcomeItem[]) =>
    api
      .post<OutcomeIngest>(`/deployments/${encodeURIComponent(deploymentId)}/outcomes`, { outcomes })
      .then((r) => r.data),
};
