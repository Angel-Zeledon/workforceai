import type { PlotlyFigure } from '@/api/types';

export type AskKind = 'numeric' | 'categorical' | 'boolean' | 'datetime';
export type AskChartType = 'bar' | 'line' | 'scatter' | 'histogram' | 'box';
export type AskFn = 'count' | 'sum' | 'mean' | 'median' | 'min' | 'max' | 'nunique';
/** An aggregation of a plan: a function, or an approved metric definition. */
export type AskAggFn = AskFn | 'metric';
export type AskPart = 'year' | 'quarter' | 'month' | 'day' | 'weekday' | 'hour';

export interface AskColumn {
  name: string;
  kind: AskKind;
  distinct: number;
  min?: string | number | null;
  max?: string | number | null;
  samples?: string[];
}

export interface AskSchema {
  rows: number;
  truncated: boolean;
  columns: AskColumn[];
  operators: Record<AskKind, string[]>;
  functions: AskFn[];
  date_parts: AskPart[];
  chart_types: AskChartType[];
  limits: {
    max_filters: number;
    max_group_by: number;
    max_aggregations: number;
    max_rows: number;
    default_rows: number;
    max_question_chars: number;
    max_rows_read: number;
  };
  llm_available: boolean;
  /** Approved metric definitions of this data source (the plan may use them). */
  metrics?: AskMetricRef[];
  /** Semantic models that read this data source (ask through one of them to use governed measures). */
  semantic_models?: Array<{ id: string; name: string }>;
}

export interface AskMetricRef {
  slug: string;
  name: string;
  version: number;
  unit: string | null;
  currency: string | null;
  approved_by: string | null;
}

/** Which approved definitions an answer used, or that it was computed ad hoc. */
export interface AskMetricInfo {
  used: Array<{
    id: string;
    slug: string;
    name: string;
    version: number;
    approved_by: string | null;
    approved_at: string | null;
    unit: string | null;
    currency: string | null;
    components?: Array<{ slug: string; name: string; version: number }>;
  }>;
  adhoc: boolean;
  reason: 'matched_not_used' | 'no_definition' | null;
  matched: string[];
  defined: number;
}

export interface AskFilter {
  column: string;
  part?: AskPart;
  op: string;
  value?: unknown;
}

export interface AskPlan {
  select?: string[];
  filters: AskFilter[];
  group_by?: Array<{ column: string; part?: AskPart; bins?: number }>;
  aggregations?: Array<{ fn: AskAggFn; column?: string; metric?: string; as: string }>;
  sort: Array<{ by: string; direction: 'asc' | 'desc' }>;
  limit: number;
  chart?: { type: AskChartType; x?: string; y?: string };
}

export interface AskResult {
  columns: string[];
  kinds: Record<string, AskKind>;
  rows: Array<Array<string | number | boolean | null>>;
  matched_rows: number;
  input_rows: number;
  truncated_input: boolean;
  correlation: number | null;
}

export interface AskTurn {
  id: string;
  created_at: string;
  source: 'llm' | 'builder';
  question: string | null;
  plan: AskPlan | null;
  result: AskResult | null;
  summary: string | null;
  model: string | null;
  error_code: string | null;
  metric_info?: AskMetricInfo | null;
  figure: PlotlyFigure | null;
}
