/** Adverse-action reason codes of a deployment: the table, a preview, the stability check, the notice. */
import { api } from '@/api/client';

export type Lang = 'en' | 'es';
export type Method = 'shapley' | 'occlusion' | 'points_below_max';
export type Baseline = 'approved' | 'all';

export interface ReasonEntry {
  code: string;
  features: string[];
  allowed: boolean;
  text: { en: string; es: string };
  note?: string;
  /** True while the text is an unreviewed suggestion. */
  generic?: boolean;
}

export interface ReasonWarning {
  kind: 'forbidden_used' | 'protected_looking_allowed' | 'unmapped' | 'generic_text' | 'unknown_feature';
  codes: string[];
  features: string[];
}

export interface CheckWarning {
  kind:
    | 'no_denials'
    | 'few_denials'
    | 'no_reasons'
    | 'dominant_reason'
    | 'unstable'
    | 'protected_driving'
    | 'forbidden_used'
    | 'protected_looking_allowed';
  code?: string;
  feature?: string;
  value?: number;
  limit?: number;
}

export interface CheckReport {
  holdout_rows: number;
  denials: number;
  denials_checked: number;
  denial_rate: number;
  no_reason_rate?: number;
  table_version: number;
  codes: Array<{ code: string; text: string; appears: number; share: number; first: number; first_share: number }>;
  stability: { twins: number; flipped: number; pairs: number; top1_agreement?: number; overlap?: number } | null;
  excluded_drivers: Array<{ feature: string; excluded: string; mean_contribution: number; first_share: number }>;
  warnings: CheckWarning[];
  checked_at?: string;
}

export interface ReasonSettings {
  adverse_decision: 'yes' | 'no';
  top_n: number;
  method: Method;
  baseline: Baseline;
  language: Lang;
  min_contribution: number;
  dominant_share: number;
}

/** `GET /deployments/:id/reason-codes`. */
export interface ReasonCodes extends ReasonSettings {
  saved: boolean;
  deployment_id: string;
  enabled: boolean;
  entries: ReasonEntry[];
  table_version: number;
  features: string[];
  features_error: { code: string; message: string; params: Record<string, unknown> } | null;
  importance: Record<string, number>;
  warnings: ReasonWarning[];
  decision_rule: { positive_class: string; threshold: number } | null;
  last_check: CheckReport | null;
  last_check_at: string | null;
}

export interface SaveBody extends Partial<ReasonSettings> {
  enabled: boolean;
  entries: ReasonEntry[];
}

export interface Reason {
  rank: number;
  code: string;
  text: string;
  text_en: string;
  text_es: string;
  impact: number;
  features: string[];
}

export interface PreviewRow {
  index: number;
  values: Record<string, string | number | boolean | null>;
  score: number;
  decision: 'yes' | 'no';
  adverse: boolean;
  reasons: Reason[];
  top_inputs: Array<{ feature: string; value: unknown; contribution: number; excluded: 'not_allowed' | 'unmapped' | null }>;
}

export interface Preview {
  source: 'sent' | 'holdout';
  baseline: { baseline: string; fallback_to_all: boolean; rows: number; holdout_rows: number };
  positive_class: string;
  threshold: number;
  rows: PreviewRow[];
}

export interface NoticeBody {
  language: Lang;
  kind: 'denial' | 'hold';
  codes?: string[];
  row?: Record<string, unknown>;
  organization?: string;
  applicant_name?: string;
  reference?: string;
  decision_date?: string;
  contact?: string;
  footer_text?: string;
}

const url = (id: string, tail = '') => `/deployments/${id}/reason-codes${tail}`;

export const reasonCodesApi = {
  get: (id: string) => api.get<ReasonCodes>(url(id)).then((r) => r.data),
  save: (id: string, body: SaveBody & { min_contribution?: number; dominant_share?: number }) =>
    api.put<ReasonCodes>(url(id), body).then((r) => r.data),
  remove: (id: string) => api.delete(url(id)).then(() => undefined),
  suggest: (id: string) =>
    api.post<{ entries: ReasonEntry[]; warnings: ReasonWarning[] }>(url(id, '/suggest')).then((r) => r.data),
  preview: (id: string, body: Partial<ReasonSettings> & { entries?: ReasonEntry[]; sample?: number; rows?: Array<Record<string, unknown>> }) =>
    api.post<Preview>(url(id, '/preview'), body).then((r) => r.data),
  check: (id: string) => api.post<CheckReport>(url(id, '/check'), {}).then((r) => r.data),
  notice: (id: string, body: NoticeBody) =>
    api.post<string>(url(id, '/notice'), body, { responseType: 'text', transformResponse: (d) => d }).then((r) => r.data),
};
