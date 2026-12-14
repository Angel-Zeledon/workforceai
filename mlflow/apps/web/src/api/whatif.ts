/**
 * What-if explorer: the same four calls for a model of a run (a trial) and for
 * a deployment. Nothing is stored by any of them.
 */
import { api } from '@/api/client';
import type { CounterfactualBody, CounterfactualResult, ExplanationItem } from '@/api/rai';

export type WhatIfTarget =
  | { kind: 'trial'; runId: string; trialId: string }
  | { kind: 'deployment'; deploymentId: string };

export type Scalar = string | number | boolean | null;
export type WhatIfRow = Record<string, Scalar>;

export interface WhatIfFeature {
  name: string;
  kind: 'number' | 'choice' | 'other';
  /** Why it may never be suggested as a change. */
  blocked: 'protected' | 'id' | 'other' | null;
  changeable: boolean;
  typical?: Scalar;
  integer?: boolean;
  min?: number;
  max?: number;
  p05?: number;
  p95?: number;
  choices?: Array<string | boolean>;
  more?: boolean;
}

export interface WhatIfMeta {
  task: 'classification' | 'regression';
  target: string;
  classes: string[] | null;
  target_info: { min?: number; max?: number; p05?: number; p95?: number; mean?: number };
  features: WhatIfFeature[];
  samples: Array<{ values: WhatIfRow; actual: Scalar }>;
  limits: { max_change_features: number; reasons: number; points: number };
}

export interface WhatIfPrediction {
  task: string;
  prediction: Scalar;
  probabilities: Record<string, number> | null;
  reasons: Array<{ feature: string; value: Scalar; effect: number }>;
  reasons_truncated: boolean;
  row: WhatIfRow;
}

export interface WhatIfSensitivity {
  feature: string;
  kind: string;
  class: string | null;
  current: Scalar;
  points: Array<{ x: Scalar; score: number | null; prediction: Scalar }>;
}

export type WhatIfGoal = { class: string } | { op: 'at_least' | 'at_most' | 'about'; value: number };

export interface WhatIfChanges {
  found: boolean;
  already: boolean;
  truncated: boolean;
  evaluated: number;
  current_prediction: Scalar;
  suggestions: Array<{
    changes: Array<{ feature: string; from: Scalar; to: Scalar }>;
    prediction: Scalar;
    cost: number;
    text: { en: string; es: string };
  }>;
}

const base = (t: WhatIfTarget) =>
  t.kind === 'trial'
    ? `/runs/${encodeURIComponent(t.runId)}/trials/${encodeURIComponent(t.trialId)}/whatif`
    : `/deployments/${encodeURIComponent(t.deploymentId)}/whatif`;

export const whatifApi = {
  meta: (t: WhatIfTarget) => api.get<WhatIfMeta>(base(t)).then((r) => r.data),
  predict: (t: WhatIfTarget, row: WhatIfRow) =>
    api.post<WhatIfPrediction>(`${base(t)}/predict`, { row }).then((r) => r.data),
  sensitivity: (t: WhatIfTarget, row: WhatIfRow, feature: string, positive_class?: string) =>
    api
      .post<WhatIfSensitivity>(`${base(t)}/sensitivity`, { row, feature, positive_class })
      .then((r) => r.data),
  changes: (t: WhatIfTarget, row: WhatIfRow, features: string[], goal: WhatIfGoal) =>
    api.post<WhatIfChanges>(`${base(t)}/changes`, { row, features, goal }).then((r) => r.data),
  /** Why the model gives this answer (Shapley values of the row). */
  explain: (t: WhatIfTarget, row: WhatIfRow, cls?: string) =>
    api
      .post<ExplanationItem>(`${base(t)}/explain`, { row, ...(cls ? { class: cls } : {}) })
      .then((r) => r.data),
  /** Nearest feasible changes that reach the goal. */
  counterfactuals: (t: WhatIfTarget, body: CounterfactualBody) =>
    api.post<CounterfactualResult>(`${base(t)}/counterfactuals`, body).then((r) => r.data),
};
