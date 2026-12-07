import type { PlotlyFigure } from '@/api/types';

export type AskKind = 'numeric' | 'categorical' | 'boolean' | 'datetime';
export type AskChartType = 'bar' | 'line' | 'scatter' | 'histogram' | 'box';
export type AskFn = 'count' | 'sum' | 'mean' | 'median' | 'min' | 'max' | 'nunique';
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
  aggregations?: Array<{ fn: AskFn; column?: string; as: string }>;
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
  figure: PlotlyFigure | null;
}
