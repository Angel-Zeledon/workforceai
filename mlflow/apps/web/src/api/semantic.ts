/** Semantic models: entities, relationships, measures with time helpers, hierarchies. */
import { api } from '@/api/client';

export type SemanticRole = 'dimension' | 'measure' | 'date' | 'key';
export type SemanticAgg = 'sum' | 'count' | 'count_distinct' | 'avg' | 'min' | 'max';
export type SemanticCardinality = 'many_to_one' | 'one_to_many' | 'one_to_one';
export type SemanticLevel = 'year' | 'quarter' | 'month' | 'day';
export type SemanticMeasureKind = 'aggregate' | 'formula' | 'metric';
export type SemanticUnit = 'money' | 'count' | 'percent' | 'other';

export interface SemanticColumn {
  name: string;
  role: SemanticRole;
  label?: string | null;
  hidden?: boolean;
}

export interface SemanticEntity {
  key: string;
  label?: string;
  data_source_id: string;
  columns?: SemanticColumn[];
}

export interface SemanticRelationship {
  id: string;
  from_entity: string;
  from_column: string;
  to_entity: string;
  to_column: string;
  cardinality: SemanticCardinality;
  active?: boolean;
  label?: string | null;
}

export interface SemanticMeasure {
  key: string;
  label?: string;
  description?: string | null;
  unit?: SemanticUnit;
  currency?: string | null;
  decimals?: number | null;
  kind: SemanticMeasureKind;
  entity?: string | null;
  agg?: SemanticAgg | null;
  expression?: string | null;
  column?: string | null;
  filters?: unknown[];
  metric?: string | null;
  formula?: string | null;
}

export interface SemanticHierarchy {
  key: string;
  label?: string;
  entity: string;
  kind: 'date' | 'columns';
  column?: string | null;
  levels: string[];
}

export interface SemanticSpec {
  entities: SemanticEntity[];
  relationships: SemanticRelationship[];
  measures: SemanticMeasure[];
  hierarchies: SemanticHierarchy[];
}

export interface SemanticModel {
  id: string;
  workspace_id: string;
  slug: string;
  name: string;
  description: string | null;
  current_version: number;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  counts: { entities: number; relationships: number; measures: number; hierarchies: number };
  spec?: SemanticSpec;
  versions?: Array<{ version: number; note: string | null; created_at: string | null }>;
}

export interface SemanticList {
  items: SemanticModel[];
  can_write: boolean;
  max_models: number | null;
}

export interface SemanticDimension {
  entity?: string;
  column?: string;
  level?: SemanticLevel;
  hierarchy?: string;
}

export interface SemanticQuery {
  measures: string[];
  dimensions?: SemanticDimension[];
  filters?: Array<{ entity: string; column: string; op: string; value?: unknown }>;
  order?: Array<{ by: string; direction: 'asc' | 'desc' }>;
  limit?: number;
}

export interface SemanticResult {
  columns: Array<{
    key: string;
    label: string;
    role: 'dimension' | 'date' | 'measure';
    unit?: SemanticUnit;
    currency?: string | null;
    decimals?: number | null;
    entity?: string | null;
  }>;
  rows: Array<Array<string | number | null>>;
  row_count: number;
  truncated: boolean;
  warnings: Array<{ code: string; params: Record<string, unknown> }>;
  explain: {
    paths: Record<string, Record<string, string[]>>;
    leaves: number;
    time_axis: string | null;
    windows: string[];
    metrics: Array<{ slug: string; name: string; version: number; approved_by: string | null }>;
    rows_touched: number;
  };
}

export interface SemanticVocabulary {
  roles: SemanticRole[];
  aggregations: SemanticAgg[];
  cardinalities: SemanticCardinality[];
  units: SemanticUnit[];
  levels: SemanticLevel[];
  measure_kinds: SemanticMeasureKind[];
  functions: { plain: string[]; time: string[] };
  caps: Record<string, number>;
}

/** A measure filter: the Ask-your-data grammar (`column`, `op`, optional `value`; date columns may carry a `part`). */
export interface SemanticFilter {
  column: string;
  op: string;
  value?: unknown;
  part?: string;
}

export interface SemanticAskSchema {
  entities: Array<{ key: string; label: string; columns: Array<{ name: string; role: SemanticRole; label: string | null }> }>;
  measures: Array<{ key: string; label: string; unit: SemanticUnit; description: string | null; formula: string | null }>;
  hierarchies: Array<{ key: string; label: string; levels: string[] }>;
  llm_available: boolean;
  max_question_chars: number;
}

/** The answer to a question: `request` is advisory (nothing is saved); `error_code` is set when it could not be answered. */
export interface SemanticAskAnswer {
  question: string;
  request: SemanticQuery | null;
  result: SemanticResult | null;
  summary: string | null;
  error_code: null | 'ask_unanswerable';
  model: string | null;
}

const base = (ws: string) => `/workspaces/${ws}/semantic-models`;

export const semanticApi = {
  vocabulary: () => api.get<SemanticVocabulary>('/semantic-models/schema').then((r) => r.data),
  list: (ws: string) => api.get<SemanticList>(base(ws)).then((r) => r.data),
  get: (ws: string, id: string) => api.get<SemanticModel>(`${base(ws)}/${id}`).then((r) => r.data),
  create: (ws: string, body: { name: string; description?: string | null; spec: SemanticSpec; note?: string }) =>
    api.post<SemanticModel>(base(ws), body).then((r) => r.data),
  update: (
    ws: string,
    id: string,
    body: { name?: string; description?: string | null; spec?: SemanticSpec; note?: string },
  ) => api.put<SemanticModel>(`${base(ws)}/${id}`, body).then((r) => r.data),
  remove: (ws: string, id: string) => api.delete<void>(`${base(ws)}/${id}`).then((r) => r.data),
  validate: (ws: string, spec: SemanticSpec) =>
    api.post<{ spec: SemanticSpec }>(`${base(ws)}/validate`, { spec }).then((r) => r.data),
  query: (ws: string, id: string, request: SemanticQuery, version?: number) =>
    api.post<SemanticResult>(`${base(ws)}/${id}/query`, { request, version }).then((r) => r.data),
  askSchema: (ws: string, id: string) => api.get<SemanticAskSchema>(`${base(ws)}/${id}/ask/schema`).then((r) => r.data),
  ask: (ws: string, id: string, question: string) =>
    api.post<SemanticAskAnswer>(`/llm/workspaces/${ws}/semantic-models/${id}/ask`, { question }).then((r) => r.data),
  importMetrics: (ws: string, id: string) =>
    api.post<{ added: number; model: SemanticModel }>(`${base(ws)}/${id}/import-metrics`).then((r) => r.data),
};
