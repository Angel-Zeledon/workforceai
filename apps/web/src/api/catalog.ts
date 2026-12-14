/** Trusted-data catalog: owners, tags, certification, column notes, glossary, search (services/api `api/catalog.py`). */
import { api } from '@/api/client';

export type Certification = 'none' | 'certified' | 'deprecated';
export const CERTIFICATIONS: readonly Certification[] = ['none', 'certified', 'deprecated'];
export type SensitivityClass = 'public' | 'internal' | 'confidential' | 'pii' | 'phi' | 'financial' | 'credential';
export const SENSITIVITY_CLASSES: readonly SensitivityClass[] = ['public', 'internal', 'confidential', 'pii', 'phi', 'financial', 'credential'];
export type FreshnessStatus = 'fresh' | 'stale' | 'no_sla' | 'unknown';
export type SortKey = 'name' | 'quality' | 'views' | 'updated';

export interface Person {
  id: string;
  name: string;
  email: string;
}

export interface Usage {
  views: number;
  viewers: number;
  last_viewed_on: string | null;
}

export interface FreshnessInfo {
  status: FreshnessStatus;
  age_hours: number | null;
  sla_hours: number | null;
  as_of: string | null;
}

export interface CatalogSummary {
  id: string;
  name: string;
  kind: string;
  description: string | null;
  tags: string[];
  owner: Person | null;
  steward: Person | null;
  certification: Certification;
  certified_at: string | null;
  deprecated_at: string | null;
  replaced_by_id: string | null;
  sensitivity: SensitivityClass | null;
  freshness: FreshnessInfo;
  contract_status: 'ok' | 'breached' | 'error' | null;
  has_contract: boolean;
  columns: number;
  columns_documented: number;
  quality_score: number;
  usage: Usage;
  updated_at: string | null;
}

export type Matched =
  | { type: 'dataset'; label: string }
  | { type: 'column'; id: string; name: string; description: string | null }
  | { type: 'tag'; name: string }
  | { type: 'term'; id: string; name: string; column?: string }
  | { type: 'metric'; label: string }
  | { type: 'feature_view'; label: string };

export interface SearchItem extends CatalogSummary {
  matched?: Matched[];
  score?: number;
}

export interface Facets {
  certification: Record<string, number>;
  sensitivity: Record<string, number>;
  freshness: Record<string, number>;
  tags: Record<string, number>;
  owners: (Person & { count: number })[];
}

export interface CatalogPage {
  items: SearchItem[];
  total: number;
  limit: number;
  offset: number;
  facets: Facets;
  query?: string;
  too_short?: boolean;
  terms?: { id: string; name: string; definition: string; status: string }[];
}

export interface TermRef {
  id: string;
  name: string;
}

export interface ColumnInfo {
  id: string;
  name: string;
  dtype: string | null;
  ordinal: number;
  description: string | null;
  tags: string[];
  sensitivity: SensitivityClass | null;
  sensitivity_source: 'manual' | 'rule' | 'llm' | null;
  present: boolean;
  terms: TermRef[];
}

export interface QualityPart {
  key: 'freshness' | 'contract' | 'documentation' | 'ownership' | 'validation';
  points: number;
  max: number;
  hint: string;
}

export interface Consumers {
  by_kind: Record<string, number>;
  total: number;
  downstream: Record<string, { kind: string; id: string; label: string; url: string | null; hops: number }[]>;
  upstream: Record<string, { kind: string; id: string; label: string; url: string | null; hops: number }[]>;
  impact: Record<string, unknown>;
  truncated: boolean;
}

export interface CatalogDetail extends CatalogSummary {
  workspace_id: string;
  columns_list: ColumnInfo[];
  terms: TermRef[];
  quality: { score: number; parts: QualityPart[] };
  contract: { status: string | null; enabled: boolean; checked_at: string | null; violations: { code: string; message: string; message_es?: string }[] } | null;
  certification_detail: {
    state: Certification;
    note: string | null;
    certified_by: Person | null;
    certified_at: string | null;
    deprecation_note: string | null;
    deprecated_at: string | null;
    replaced_by: { id: string; name: string } | null;
  };
  versions: { id: string; version: number; status: string; rows: number | null; bytes: number | null; trigger: string | null; created_at: string | null; columns: number }[];
  can_certify: boolean;
  consumers?: Consumers | null;
}

export interface Suggestion {
  column: string;
  sensitivity: SensitivityClass;
  source: 'rule' | 'llm';
  rule: string | null;
  basis: 'name' | 'value' | 'llm';
  reason?: string;
}

export interface Suggestions {
  data_source_id: string;
  suggestions: Suggestion[];
  llm_fallback: 'no_llm' | 'llm_failed' | null;
  summary: string;
}

export interface Term {
  id: string;
  name: string;
  definition: string;
  synonyms: string[];
  status: 'draft' | 'approved';
  owner: Person | null;
  created_at: string | null;
  updated_at: string | null;
  targets?: { kind: 'column' | 'dataset' | 'metric'; id: string; label: string; data_source_id: string | null }[];
}

export interface CatalogLimits {
  terms: number;
  terms_max: number | null;
  llm_today: number;
  llm_per_day_max: number | null;
  classes: SensitivityClass[];
}

export interface CatalogFilters {
  q?: string;
  tag?: string;
  owner?: string;
  steward?: string;
  certification?: Certification;
  sensitivity?: SensitivityClass;
  term?: string;
  freshness?: FreshnessStatus;
  sort?: SortKey | 'relevance';
  limit?: number;
  offset?: number;
}

const w = (ws: string) => `/workspaces/${ws}`;
/** Query params without the empty ones. */
const clean = (p: object): Record<string, string | number> =>
  Object.fromEntries(Object.entries(p).filter(([, v]) => v !== undefined && v !== '' && v !== null)) as Record<string, string | number>;

export const catalogApi = {
  list: (ws: string, f: CatalogFilters = {}) => api.get<CatalogPage>(`${w(ws)}/catalog`, { params: clean(f) }).then((r) => r.data),
  search: (ws: string, f: CatalogFilters = {}) => api.get<CatalogPage>(`${w(ws)}/catalog/search`, { params: clean(f) }).then((r) => r.data),
  limits: (ws: string) => api.get<CatalogLimits>(`${w(ws)}/catalog/limits`).then((r) => r.data),
  detail: (ds: string, opts: { lineage?: boolean; track?: boolean } = {}) =>
    api.get<CatalogDetail>(`/data-sources/${ds}/catalog`, { params: { lineage: opts.lineage ?? true, track: opts.track ?? false } }).then((r) => r.data),
  putAsset: (ds: string, body: { description?: string | null; owner_id?: string | null; steward_id?: string | null; tags?: string[] }) =>
    api.put<CatalogDetail>(`/data-sources/${ds}/catalog`, body).then((r) => r.data),
  putColumn: (ds: string, name: string, body: { description?: string | null; tags?: string[]; sensitivity?: SensitivityClass | null }) =>
    api.put<ColumnInfo>(`/data-sources/${ds}/catalog/columns/${encodeURIComponent(name)}`, body).then((r) => r.data),
  bulkColumns: (
    ds: string,
    columns: { column: string; description?: string | null; sensitivity?: SensitivityClass | null; sensitivity_source?: 'manual' | 'rule' | 'llm' }[],
  ) => api.post<{ updated: number }>(`/data-sources/${ds}/catalog/columns/bulk`, { columns }).then((r) => r.data),
  suggest: (ds: string, useLlm: boolean) =>
    api.post<Suggestions>(`/data-sources/${ds}/catalog/sensitivity/suggestions`, { use_llm: useLlm }).then((r) => r.data),
  certify: (ds: string, note?: string) => api.post<CatalogDetail>(`/data-sources/${ds}/catalog/certify`, { note: note || null }).then((r) => r.data),
  uncertify: (ds: string) => api.post<CatalogDetail>(`/data-sources/${ds}/catalog/uncertify`).then((r) => r.data),
  deprecate: (ds: string, body: { note?: string; replaced_by_id?: string | null }) =>
    api.post<CatalogDetail>(`/data-sources/${ds}/catalog/deprecate`, body).then((r) => r.data),
  terms: (ws: string, q?: string) => api.get<{ items: Term[]; total: number }>(`${w(ws)}/glossary`, { params: clean({ q }) }).then((r) => r.data),
  term: (id: string) => api.get<Term>(`/glossary/${id}`).then((r) => r.data),
  createTerm: (ws: string, body: { name: string; definition?: string; synonyms?: string[]; status?: 'draft' | 'approved' }) =>
    api.post<Term>(`${w(ws)}/glossary`, body).then((r) => r.data),
  updateTerm: (id: string, body: { name?: string; definition?: string; synonyms?: string[]; status?: 'draft' | 'approved' }) =>
    api.put<Term>(`/glossary/${id}`, body).then((r) => r.data),
  deleteTerm: (id: string) => api.delete(`/glossary/${id}`).then(() => undefined),
  linkTerm: (id: string, kind: 'column' | 'dataset' | 'metric', target: string) =>
    api.post<Term>(`/glossary/${id}/links`, { kind, id: target }).then((r) => r.data),
  unlinkTerm: (id: string, kind: 'column' | 'dataset' | 'metric', target: string) =>
    api.delete<Term>(`/glossary/${id}/links/${kind}/${target}`).then((r) => r.data),
};

/** The words of a comma separated field as clean tags. */
export function splitTags(text: string): string[] {
  return [...new Set(text.split(',').map((t) => t.trim().toLowerCase()).filter(Boolean))];
}
