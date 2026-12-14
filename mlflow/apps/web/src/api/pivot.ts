/** Pivot tables and exploration: typed client for `/datasets/{id}/pivot` and `/pivots`. */
import { api } from '@/api/client';

export type PivotKind = 'pivot' | 'segment_compare' | 'cohort' | 'funnel';
export type FieldKind = 'numeric' | 'categorical' | 'boolean' | 'datetime';
export type PivotFn = 'sum' | 'mean' | 'median' | 'min' | 'max' | 'count' | 'nunique';
export type PercentOf = 'row' | 'column' | 'total';

export interface PivotColumn {
  name: string;
  kind: FieldKind;
  distinct: number;
  min?: string | number | null;
  max?: string | number | null;
  samples?: string[];
}

export interface PivotMetricRef {
  slug: string;
  name: string;
  unit: string | null;
  currency: string | null;
  version: number;
}

export interface PivotSchema {
  rows: number;
  truncated: boolean;
  columns: PivotColumn[];
  kinds: PivotKind[];
  functions: PivotFn[];
  buckets: string[];
  date_parts: string[];
  operators: Record<FieldKind, string[]>;
  percent_of: PercentOf[];
  chart_types: string[];
  cohort_periods: string[];
  metrics: PivotMetricRef[];
  limits: {
    max_cells: number;
    max_row_dims: number;
    max_column_dims: number;
    max_measures: number;
    max_filters: number;
    max_top_n: number;
    max_steps: number;
    max_periods: number;
    max_rows_read: number;
    max_saved: number | null;
    saved: number;
  };
}

/** A spec is plain JSON the server validates; the UI builds it in `exploreSpec.ts`. */
export type PivotSpec = Record<string, unknown>;

export interface HeaderCell {
  label: string;
  span: number;
  special?: 'other' | 'empty' | null;
  total?: boolean;
  measure?: boolean;
  role?: 'a' | 'b' | 'difference' | 'change';
}

export interface GridRow {
  type: 'data' | 'subtotal' | 'total';
  keys: string[];
  specials?: Array<string | null>;
  cells: Array<number | string | null>;
}

export interface GridMeasure {
  alias: string;
  fn: string;
  percent: boolean;
  value: 'number' | 'date';
}

export interface PivotResult {
  kind: PivotKind;
  row_dims: Array<{ label: string; column: string; kind: string }>;
  header_levels: HeaderCell[][];
  leaves: Array<{ id: string; measure: string; total: boolean; role?: string }>;
  rows: GridRow[];
  measures: GridMeasure[];
  chart: {
    x: string[];
    x_kind: string;
    series: Array<{ name: string; values: Array<number | null> }>;
    suggested: string;
    truncated_series: boolean;
  };
  meta: {
    input_rows: number;
    matched_rows: number;
    truncated_input: boolean;
    elapsed_ms: number;
    cells: number;
    metrics: Array<{ slug: string; name: string; version: number }>;
  };
}

export interface PivotRun {
  spec: PivotSpec;
  result: PivotResult;
}

export interface SavedPivot {
  id: string;
  workspace_id: string;
  data_source_id: string;
  name: string;
  owner: { id: string; name: string } | null;
  spec: PivotSpec;
  kind: PivotKind;
  created_at: string;
  updated_at: string;
}

export const pivotApi = {
  schema: (wsId: string, dataSourceId: string) =>
    api.get<PivotSchema>(`/workspaces/${wsId}/datasets/${dataSourceId}/pivot/schema`).then((r) => r.data),
  run: (wsId: string, dataSourceId: string, spec: PivotSpec) =>
    api.post<PivotRun>(`/workspaces/${wsId}/datasets/${dataSourceId}/pivot`, { spec }).then((r) => r.data),
  list: (wsId: string, dataSourceId?: string) =>
    api
      .get<SavedPivot[]>(`/workspaces/${wsId}/pivots`, { params: dataSourceId ? { data_source_id: dataSourceId } : {} })
      .then((r) => r.data),
  create: (wsId: string, body: { name: string; data_source_id: string; spec: PivotSpec }) =>
    api.post<SavedPivot>(`/workspaces/${wsId}/pivots`, body).then((r) => r.data),
  get: (wsId: string, id: string) => api.get<SavedPivot>(`/workspaces/${wsId}/pivots/${id}`).then((r) => r.data),
  /** Rename and / or replace the spec. Owner or admin only (coded 403 `pivot_owner_only`); a taken name is a coded 409. */
  update: (wsId: string, id: string, body: { name?: string; spec?: PivotSpec }) =>
    api.patch<SavedPivot>(`/workspaces/${wsId}/pivots/${id}`, body).then((r) => r.data),
  remove: (wsId: string, id: string) => api.delete<void>(`/workspaces/${wsId}/pivots/${id}`).then((r) => r.data),
};
