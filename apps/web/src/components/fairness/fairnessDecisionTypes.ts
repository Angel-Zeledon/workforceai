/** Shapes of the fairness-at-the-decision API (`.../fairness/decision`, `/deployments/{id}/fairness-monitor`). */
import type { FairnessCandidate } from './fairnessTypes';

export type DecisionStatus = 'ok' | 'inconclusive' | 'flag' | 'insufficient' | 'reference';

export type Interval = [number, number] | null;

export interface DecisionLabelled {
  n: number;
  n_should_approve: number;
  n_should_deny: number;
  tpr: number | null;
  tpr_ci: Interval;
  fnr: number | null;
  fpr: number | null;
  fpr_ci: Interval;
  eo_gap: number | null;
  eo_gap_ci: Interval;
  eo_status: DecisionStatus;
  fpr_gap: number | null;
  fpr_gap_ci: Interval;
  fpr_status: DecisionStatus;
}

export interface DecisionGroup {
  value: string;
  n: number;
  small: boolean;
  limited: boolean;
  approved: number;
  approval_rate: number | null;
  approval_ci: Interval;
  air: number | null;
  air_ci: Interval;
  approval_difference: number | null;
  four_fifths_point: boolean | null;
  status: DecisionStatus;
  labelled: DecisionLabelled | null;
}

export interface DecisionFlag {
  attribute?: string;
  measure: 'adverse_impact_ratio' | 'equal_opportunity_difference' | 'fpr_difference';
  group: string;
  value: number | null;
  ci_low: number | null;
  ci_high: number | null;
  status: 'flag';
}

export interface DecisionAttribute {
  column: string;
  kind: 'dataset' | 'test_only' | 'custom';
  reference_group: string | null;
  groups: DecisionGroup[];
  summary: {
    status: DecisionStatus;
    groups_compared: number;
    min_air: number | null;
    min_air_group: string | null;
    flags: DecisionFlag[];
  };
}

export interface DecisionResult {
  schema: string;
  computed_at: string;
  source: 'holdout' | 'production';
  positive_class: string | null;
  favourable: 'yes' | 'no';
  cutoff: { source: string | null; threshold: number | null };
  rows_scored: number;
  min_group_rows: number;
  test_only: { matched_rows: number; match_rate: number; columns: string[] } | null;
  status: DecisionStatus;
  flags: DecisionFlag[];
  attributes: DecisionAttribute[];
  warnings: Array<{ kind: string; params: Record<string, unknown> }>;
  request?: { custom_groups?: CustomAttribute[] };
  mitigations: Array<{ kind: string; params: Record<string, unknown> }>;
}

export interface DecisionState {
  task: string;
  target: string;
  classes: string[];
  default_positive_class: string | null;
  candidates: FairnessCandidate[];
  analysis: DecisionResult | null;
  cutoff: { source: string; threshold: number | null };
  max_attributes: number;
}

export interface TestOnlySpec {
  data_source_id: string;
  id_column: string;
  join_column?: string;
  columns: string[];
}

export type RuleOp = 'eq' | 'ne' | 'lt' | 'le' | 'gt' | 'ge' | 'in';

export interface CustomRule {
  column: string;
  op: RuleOp;
  value: string | number | string[];
}

export interface CustomGroup {
  label: string;
  all: CustomRule[];
}

export interface CustomAttribute {
  name: string;
  groups: CustomGroup[];
}

export interface GroupsPreview {
  min_group_rows: number;
  attributes: Array<{
    name: string;
    rows: number;
    groups: Array<{ label: string; n: number; small: boolean }>;
  }>;
}

export interface DecisionRequest {
  columns: Array<{ column: string }>;
  custom_groups?: CustomAttribute[];
  test_only?: TestOnlySpec;
  favourable: 'yes' | 'no';
  threshold?: number;
  positive_class?: string;
}

export interface FairnessCheckRow {
  id: string;
  status: DecisionStatus;
  rows_scored: number;
  flags: DecisionFlag[];
  new_flags: DecisionFlag[];
  created_at: string | null;
  source: string;
}

export interface FairnessMonitorState {
  deployment_id: string;
  enabled: boolean;
  interval_seconds: number | null;
  has_decision_rule: boolean;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  latest_check: FairnessCheckRow | null;
}

export interface FairnessMonitorRequest {
  enabled: boolean;
  interval_seconds: number;
  columns: Array<{ column: string }>;
  custom_groups?: CustomAttribute[];
  test_only: TestOnlySpec;
  favourable: 'yes' | 'no';
}
