/** Shapes of the fairness analysis API (`/runs/{run}/trials/{trial}/fairness`). */

export type Verdict = 'ok' | 'review' | 'risk' | 'unknown';

export interface FairnessGroup {
  value: string;
  n: number;
  small: boolean;
  limited: boolean;
  // classification
  positive_rate?: number | null;
  selection_rate?: number | null;
  accuracy?: number | null;
  tpr?: number | null;
  fpr?: number | null;
  precision?: number | null;
  // regression
  mean_actual?: number;
  mean_predicted?: number;
  mean_error?: number;
  mae?: number;
}

export interface Threshold {
  kind: 'max' | 'min';
  ok: number;
  review: number;
}

export interface Disparity {
  value: number | null;
  verdict: Verdict;
  threshold: Threshold;
  highest: string;
  lowest: string;
  groups_compared: number;
  four_fifths_pass?: boolean;
  driven_by?: 'tpr' | 'fpr';
}

export interface FairnessWarning {
  kind: string;
  params: { groups?: string[]; columns?: string[]; min_rows?: number; rows?: number };
}

export interface Mitigation {
  kind: string;
  params: { columns?: string[]; legal_warning?: boolean };
}

export interface Proxy {
  column: string;
  strength: number;
  level: 'strong' | 'moderate';
  importance: number | null;
}

export interface WhatIf {
  applied: false;
  accuracy_before: number | null;
  accuracy_after: number | null;
  demographic_parity_difference_before: number | null;
  demographic_parity_difference_after: number | null;
  groups: Array<{ value: string; threshold: number | null; selection_rate: number | null }>;
}

export interface FairnessAttribute {
  column: string;
  grouping: { kind: string; bands?: string[] };
  is_model_input: boolean;
  groups: FairnessGroup[];
  disparities: Record<string, Disparity>;
  overall: Verdict;
  warnings: FairnessWarning[];
  proxies: Proxy[];
  what_if: WhatIf | null;
  mitigations: Mitigation[];
}

export interface FairnessAnalysis {
  task: string;
  target: string;
  computed_at: string;
  rows_scored: number;
  min_group_rows: number;
  positive_class: string | null;
  attributes: FairnessAttribute[];
}

export interface FairnessCandidate {
  column: string;
  kind: 'numeric' | 'categorical';
  n_unique: number;
  suggested: boolean;
  is_age: boolean;
}

export interface FairnessState {
  task: string;
  target: string;
  analysis: FairnessAnalysis | null;
  candidates: FairnessCandidate[];
  min_group_rows: number;
  max_attributes: number;
  classes?: string[];
  default_positive_class?: string | null;
}

export interface FairnessRequest {
  columns: Array<{ column: string; bins?: number[] }>;
  positive_class?: string | null;
}
