/** Governed metric definitions (net sales, orders, average order value). */
import { api } from '@/api/client';

export type MetricAggregation = 'sum' | 'count' | 'count_distinct' | 'avg' | 'ratio';
export type MetricUnit = 'money' | 'count' | 'percent' | 'other';

export interface MetricFilter {
  column: string;
  op: string;
  value?: unknown;
  part?: string;
}

export interface MetricSpec {
  name: string;
  synonyms: { en: string[]; es: string[] };
  description: string | null;
  aggregation: MetricAggregation;
  expression: string | null;
  column: string | null;
  numerator: string | null;
  denominator: string | null;
  filters: MetricFilter[];
  time_column: string | null;
  unit: MetricUnit;
  currency: string | null;
}

export interface MetricVersionInfo {
  version: number;
  status: 'draft' | 'approved' | 'superseded';
  note: string | null;
  spec: MetricSpec;
  created_at: string;
  created_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
}

export interface MetricDefinition {
  id: string;
  workspace_id: string;
  data_source_id: string;
  slug: string;
  name: string;
  status: 'draft' | 'approved';
  approved_version: number | null;
  latest_version: number | null;
  has_pending_draft: boolean;
  seeded: boolean;
  owner: { id: string | null; name: string | null } | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
  spec: MetricSpec | null;
  draft_spec?: MetricSpec;
  draft_version?: number;
  formula_text: string | null;
  versions?: MetricVersionInfo[];
}

export interface MetricList {
  items: MetricDefinition[];
  can_write: boolean;
  can_approve: boolean;
}

/** The fields the form sends (the server fills the rest). */
export type MetricSpecInput = Partial<Omit<MetricSpec, 'synonyms'>> & {
  name?: string;
  synonyms?: { en: string[]; es: string[] };
};

export const metricsApi = {
  list: (workspace_id: string, data_source_id?: string) =>
    api
      .get<MetricList>(`/workspaces/${workspace_id}/metric-definitions`, {
        params: data_source_id ? { data_source_id } : undefined,
      })
      .then((r) => r.data),
  get: (id: string) => api.get<MetricDefinition>(`/metric-definitions/${id}`).then((r) => r.data),
  create: (workspace_id: string, data_source_id: string, spec: MetricSpecInput, note?: string) =>
    api
      .post<MetricDefinition>(`/workspaces/${workspace_id}/metric-definitions`, {
        data_source_id,
        spec,
        note,
      })
      .then((r) => r.data),
  update: (id: string, spec: MetricSpecInput, note?: string) =>
    api.patch<MetricDefinition>(`/metric-definitions/${id}`, { spec, note }).then((r) => r.data),
  approve: (id: string) =>
    api.post<MetricDefinition>(`/metric-definitions/${id}/approve`).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/metric-definitions/${id}`).then((r) => r.data),
  suggest: (data_source_id: string) =>
    api
      .post<{ created: MetricDefinition[]; skipped: string[] }>(
        `/data-sources/${data_source_id}/metric-definitions/suggest`,
      )
      .then((r) => r.data),
};
