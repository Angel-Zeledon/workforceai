/** Shapes of the uplift API (`/runs/{run}/uplift`). */

export type UpliftMethod = 't_learner' | 's_learner';
export type UpliftModel = 'gradient_boosting' | 'random_forest' | 'linear';
export type UpliftVerdict = 'clear' | 'weak' | 'none';

export interface UpliftCandidate {
  column: string;
  values: string[];
  suggested_treated: string | null;
}

export interface UpliftOptions {
  task: string;
  target: string;
  candidates: UpliftCandidate[];
  classes?: string[];
  default_positive_class?: string | null;
  limits: {
    min_group_rows: number;
    limited_group_rows: number;
    min_arm_share: number;
    warn_arm_share?: number;
    min_events: number;
    max_rows: number;
    balance_auc_review: number;
    balance_auc_refuse: number;
  };
}

export interface UpliftRequest {
  treatment: string;
  treated_value?: string;
  positive_class?: string;
  method: UpliftMethod;
  model: UpliftModel;
  top_percent: number;
  value_per_outcome?: number;
  cost_per_contact?: number;
  cost_per_redemption?: number;
}

export interface UpliftDecile {
  decile: number;
  n: number;
  n_treated: number;
  n_control: number;
  predicted_uplift: number | null;
  observed_uplift: number | null;
}

export interface UpliftTargetRow {
  row: number;
  uplift: number | null;
  values: Record<string, string | number | boolean | null>;
}

export interface UpliftWarning {
  kind: string;
  params: Record<string, unknown>;
}

export interface UpliftResult {
  task: string;
  method: UpliftMethod;
  model: UpliftModel;
  outcome: { column: string; kind: 'binary' | 'numeric'; positive_class: string | null };
  treatment: {
    column: string;
    treated_value: string;
    n_treated: number;
    n_control: number;
    treated_share: number;
  };
  rows_used: number;
  folds: number;
  balance: { auc: number; verdict: 'ok' | 'review' | 'risk' };
  average_effect: {
    treated: number | null;
    control: number | null;
    effect: number | null;
    ci_low: number | null;
    ci_high: number | null;
    significant: boolean;
  };
  curves: { fraction: number[]; qini: number[]; random: number[]; uplift: number[] };
  qini_coefficient: number;
  deciles: UpliftDecile[];
  segments: { persuadables: number; sleeping_dogs: number; neutral: number };
  segment_threshold: number;
  targeting: {
    top_percent: number;
    selected: number;
    predicted_uplift: number | null;
    observed_uplift: number | null;
    gain_over_everyone: number | null;
    n_treated: number;
    n_control: number;
    shown_columns: string[];
    rows: UpliftTargetRow[];
  };
  economics: {
    value_per_outcome: number;
    cost_per_contact: number;
    cost_per_redemption?: number;
    best_interval?: { profit_low: number | null; profit_high: number | null };
    best_fraction: number;
    best_profit_per_1000: number;
    contact_all_profit_per_1000: number;
    curve: Array<{ fraction: number; profit_per_1000: number }>;
  } | null;
  verdict: UpliftVerdict;
  warnings: UpliftWarning[];
}
