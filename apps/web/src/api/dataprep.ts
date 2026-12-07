/** Prepare data: recipes that build a derived dataset (REST `data-prep`). */
import { api } from './client';
import type { DataSource } from './types';

export type PrepOp =
  | 'join'
  | 'union'
  | 'filter'
  | 'select'
  | 'rename'
  | 'group_by'
  | 'pivot'
  | 'unpivot'
  | 'compute'
  | 'sort'
  | 'dedupe'
  | 'sample';

export type JoinHow = 'inner' | 'left' | 'right' | 'outer';
export type AggFn = 'count' | 'sum' | 'mean' | 'min' | 'max' | 'median' | 'nunique' | 'first' | 'last';
export type FilterOperator =
  | 'eq'
  | 'ne'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte'
  | 'contains'
  | 'not_contains'
  | 'startswith'
  | 'endswith'
  | 'in'
  | 'not_in'
  | 'is_null'
  | 'not_null';
export type AsOfDirection = 'backward' | 'forward' | 'nearest';

export interface KeyPair {
  left: string;
  right: string;
}
export interface Condition {
  column: string;
  operator: FilterOperator;
  value?: string | number | boolean | Array<string | number | boolean> | null;
}
export interface Aggregation {
  fn: AggFn;
  column: string;
  as?: string | null;
}

/** One step. Only the fields of its `op` are used; the server drops the rest. */
export interface PrepStep {
  id: string;
  op: PrepOp;
  /** What the step reads: an input name or an earlier step id. */
  source: string;
  // join / union
  with?: string;
  how?: JoinHow;
  keys?: KeyPair[] | string[];
  coerce_keys?: boolean;
  as_of?: { left: string; right: string; direction: AsOfDirection; tolerance_days?: number | null } | null;
  origin_column?: string | null;
  // filter
  mode?: 'all' | 'any' | 'keep' | 'drop';
  conditions?: Condition[];
  // select / dedupe
  columns?: string[] | string;
  keep?: 'first' | 'last' | 'none';
  // rename
  renames?: Array<{ from: string; to: string }>;
  // group_by
  aggregations?: Aggregation[];
  // pivot
  index?: string[];
  values?: string;
  agg?: AggFn;
  // unpivot
  id_columns?: string[];
  value_columns?: string[];
  name_column?: string;
  value_column?: string;
  // compute
  name?: string;
  expression?: string;
  overwrite?: boolean;
  // sort
  by?: Array<{ column: string; ascending: boolean }>;
  // sample
  n?: number | null;
  fraction?: number | null;
  seed?: number;
}

export interface Recipe {
  version: 1;
  target: string | null;
  inputs: Array<{ alias: string; data_source_id: string }>;
  steps: PrepStep[];
  output?: string;
}

export interface PrepWarning {
  code: string;
  severity: 'warning' | 'info';
  params: Record<string, unknown>;
  step?: string;
}
export interface PrepError {
  code: string;
  message: string;
  params: Record<string, unknown>;
  step?: string | null;
}
export interface PrepColumn {
  name: string;
  type: 'number' | 'text' | 'bool' | 'date';
}
export interface PrepStepReport {
  id: string;
  op: PrepOp;
  source: string;
  rows_in: number;
  rows_out: number;
  columns: PrepColumn[];
  preview: Array<Record<string, unknown>>;
  warnings: PrepWarning[];
  seconds: number;
  error: PrepError | null;
}
export interface PrepPreview {
  steps: PrepStepReport[];
  warnings: PrepWarning[];
  error: PrepError | null;
  inputs: Record<string, { name: string; total_rows: number; used_rows: number; sampled: boolean }>;
  sampled: boolean;
  rows: number | null;
  columns: PrepColumn[];
}

export interface Derivation {
  derived: boolean;
  status?: 'draft' | 'building' | 'ready' | 'failed';
  error?: PrepError | null;
  recipe?: Recipe | null;
  inputs?: Array<{
    alias: string;
    data_source_id: string;
    name: string | null;
    exists: boolean;
    kind: string | null;
    rows: number | null;
    changed: boolean;
  }>;
  stale?: boolean;
  auto_recompute?: boolean;
  computed_at?: string | null;
  warnings?: PrepWarning[];
  steps?: Array<{ id: string; op: PrepOp; rows_in: number; rows_out: number }>;
  rows?: number | null;
  dependents: Array<{ id: string; name: string }>;
  upstream: Array<{ id: string; name: string | null; kind: string | null }>;
}

export interface PrepSchema {
  version: number;
  ops: PrepOp[];
  functions: Record<string, { min_args: number; max_args: number | null }>;
  limits: Record<string, number>;
}

export const dataPrepApi = {
  schema: () => api.get<PrepSchema>('/data-prep/schema').then((r) => r.data),
  preview: (workspaceId: string, recipe: Recipe, signal?: AbortSignal) =>
    api
      .post<PrepPreview>(`/workspaces/${workspaceId}/data-prep/preview`, { recipe }, { signal })
      .then((r) => r.data),
  create: (
    workspaceId: string,
    body: { name: string; description?: string | null; recipe: Recipe; auto_recompute: boolean },
  ) => api.post<DataSource>(`/workspaces/${workspaceId}/data-prep`, body).then((r) => r.data),
  updateRecipe: (id: string, body: { recipe: Recipe; auto_recompute?: boolean }) =>
    api.put<DataSource>(`/data-sources/${id}/recipe`, body).then((r) => r.data),
  recompute: (id: string) => api.post<DataSource>(`/data-sources/${id}/recompute`).then((r) => r.data),
  derivation: (id: string) => api.get<Derivation>(`/data-sources/${id}/derivation`).then((r) => r.data),
};
