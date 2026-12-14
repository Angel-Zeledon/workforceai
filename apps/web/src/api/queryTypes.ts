/** SQL editor (queries): run, visual design, schema, saved queries. */

export type QueryParamType =
  | 'text'
  | 'integer'
  | 'number'
  | 'boolean'
  | 'date'
  | 'datetime'
  | 'list_text'
  | 'list_integer'
  | 'list_number';

export const QUERY_PARAM_TYPES: QueryParamType[] = [
  'text',
  'integer',
  'number',
  'boolean',
  'date',
  'datetime',
  'list_text',
  'list_integer',
  'list_number',
];

export interface QueryParamDef {
  name: string;
  type: QueryParamType;
  default?: unknown;
  label?: string | null;
}

export type QueryColumnType = 'integer' | 'number' | 'boolean' | 'datetime' | 'text' | 'unknown';

export interface QueryColumn {
  name: string;
  type: QueryColumnType;
}

export type QueryAggFn = 'count' | 'sum' | 'avg' | 'min' | 'max' | 'count_distinct';
export type QueryFilterOp =
  | 'eq'
  | 'ne'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte'
  | 'in'
  | 'not_in'
  | 'between'
  | 'contains'
  | 'starts_with'
  | 'ends_with'
  | 'is_null'
  | 'not_null';

export interface QueryFilter {
  column: string;
  op: QueryFilterOp;
  value?: unknown;
}

export interface QuerySpec {
  table: string;
  columns?: { name: string; as?: string }[];
  aggregates?: { fn: QueryAggFn; column?: string | null; as?: string }[];
  filters?: QueryFilter[];
  group_by?: string[];
  order_by?: { by: string; direction: 'asc' | 'desc' }[];
  limit?: number;
}

/** Exactly one of the two ids names where the query runs. */
export interface QuerySource {
  connection_id?: string | null;
  data_source_id?: string | null;
}

export interface QueryRunBody extends QuerySource {
  sql?: string | null;
  spec?: QuerySpec | null;
  parameters?: QueryParamDef[];
  params?: Record<string, unknown>;
  limit?: number | null;
}

export interface QueryResult {
  columns: QueryColumn[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  row_limit: number;
  elapsed_ms: number;
  source: { kind: 'connection' | 'upload'; dialect: string; table: string | null };
  source_truncated: boolean;
  mode: 'sql' | 'visual';
  sql: string;
  saved_query?: { id: string; name: string; version: number };
}

export interface SchemaTable {
  name: string;
  columns: QueryColumn[] | null;
}

export interface QuerySchema {
  dialect: string;
  tables: SchemaTable[];
  truncated: boolean;
}

export interface SavedQuery extends QuerySource {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  owner_id: string | null;
  mode: 'sql' | 'visual';
  parameters: QueryParamDef[];
  version: number;
  created_at: string;
  updated_at: string;
  sql?: string | null;
  spec?: QuerySpec | null;
}

export interface SavedQueryCreate extends QuerySource {
  name: string;
  description?: string | null;
  sql?: string | null;
  spec?: QuerySpec | null;
  parameters?: QueryParamDef[];
  note?: string | null;
}

export interface SavedQueryVersion {
  version: number;
  mode: 'sql' | 'visual';
  sql: string | null;
  spec: QuerySpec | null;
  parameters: QueryParamDef[];
  note: string | null;
  created_at: string;
}
