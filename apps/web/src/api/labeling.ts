/** Data labeling: projects, queue, review, agreement, pre-labels, active learning, export. */
import { api } from '@/api/client';

export type LabelingModality = 'tabular' | 'text' | 'image';
export type LabelingTask = 'classification' | 'multilabel' | 'spans' | 'boxes';
export type LabelingRole = 'manager' | 'reviewer' | 'annotator' | 'viewer';
export type ItemStatus = 'open' | 'agreed' | 'conflict' | 'adjudicated';

export interface LabelDef {
  name: string;
  color: string | null;
  key: string | null;
}

export interface Span {
  start: number;
  end: number;
  label: string;
}

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
}

/** What an answer looks like for each task. */
export type LabelValue = string | string[] | Span[] | Box[];

export interface Suggestion {
  label: LabelValue;
  confidence: number | null;
  source: 'model' | 'llm' | 'import';
  ref: string | null;
}

export interface ItemPayload {
  text?: string;
  truncated?: boolean;
  fields?: Record<string, string>;
  sha256?: string;
  name?: string;
  w?: number | null;
  h?: number | null;
}

export interface LabelingItem {
  id: string;
  ordinal: number;
  payload: ItemPayload;
  status: ItemStatus;
  n_annotations: number;
  suggestion: Suggestion | null;
  my_label: LabelValue | null;
  priority?: number;
  final_label?: LabelValue | null;
  final_source?: string | null;
  final_by?: string | null;
  final_at?: string | null;
  final_note?: string | null;
  annotations?: { user_id: string; label: LabelValue; used_suggestion: boolean; seconds: number | null }[];
}

export interface PrelabelInfo {
  kind: 'model' | 'llm' | 'import';
  name?: string;
  applied: number;
  skipped: number;
  at: string;
}

export interface ExportRecord {
  at: string;
  prefix: string;
  rows: number;
  labeled: number;
  dataset_id: string | null;
  data_source_id: string | null;
  version: number;
}

export interface LabelingProject {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  data_source_id: string;
  dataset_id: string | null;
  modality: LabelingModality;
  task: LabelingTask;
  schema: { labels: LabelDef[]; instructions: string };
  text_column: string | null;
  display_columns: string[] | null;
  annotators_per_item: number;
  consensus: 'unanimous' | 'majority';
  show_suggestions: boolean;
  status: 'active' | 'paused' | 'closed';
  item_count: number;
  labeled?: number;
  created_at: string;
  my_role: LabelingRole;
  prelabel: PrelabelInfo | null;
  exports: ExportRecord[];
}

export interface LabelingOptions {
  modalities: Record<LabelingModality, LabelingTask[]>;
  consensus_rules: string[];
  limits: {
    max_items: number;
    max_items_from_license: boolean;
    max_projects: number;
    max_members: number;
    max_annotators_per_item: number;
    min_labels: number;
    max_labels: number;
    min_labeled_for_active_learning: number;
  };
  active_learning: { measures: string[]; strategies: string[] };
}

export interface LabelingMember {
  user_id: string;
  role: 'annotator' | 'reviewer';
  email: string | null;
  name: string | null;
  answered: number;
}

export interface Agreement {
  items_compared: number;
  percent_agreement: number | null;
  fleiss_kappa: number | null;
  cohen_kappa_mean: number | null;
  mean_overlap: number | null;
  band: string | null;
}

export interface ActiveLearningState {
  enabled: boolean;
  every: number | null;
  measure: string | null;
  strategy: string | null;
  last_run_at: string | null;
  info: Record<string, number> | null;
  labeled: number;
  labeled_since_last_run: number;
  retrain_due: boolean;
}

export interface LabelingProgress {
  total: number;
  labeled: number;
  percent_done: number;
  counts: Record<ItemStatus, number>;
  agreement: Agreement;
  annotators: {
    user_id: string;
    name: string | null;
    answered: number;
    avg_seconds: number | null;
    agreement_with_final: number | null;
    used_suggestion: number;
  }[];
  suggestion_accept_rate: number | null;
  label_distribution: Record<string, number>;
  daily: { day: string; answers: number }[];
  active_learning: ActiveLearningState;
  prelabel: PrelabelInfo | null;
}

export interface CreateLabelingProject {
  name: string;
  description?: string;
  data_source_id: string;
  modality: LabelingModality;
  task: LabelingTask;
  schema: { labels: { name: string }[]; instructions: string };
  text_column?: string;
  display_columns?: string[];
  annotators_per_item: number;
  consensus: 'unanimous' | 'majority';
  show_suggestions: boolean;
  max_items?: number;
}

const enc = encodeURIComponent;

export const labelingApi = {
  options: (ws: string) =>
    api.get<LabelingOptions>(`/workspaces/${enc(ws)}/labeling/options`).then((r) => r.data),
  list: (ws: string) =>
    api.get<LabelingProject[]>(`/workspaces/${enc(ws)}/labeling/projects`).then((r) => r.data),
  create: (ws: string, body: CreateLabelingProject) =>
    api.post<LabelingProject>(`/workspaces/${enc(ws)}/labeling/projects`, body).then((r) => r.data),
  get: (id: string) => api.get<LabelingProject>(`/labeling/projects/${enc(id)}`).then((r) => r.data),
  patch: (
    id: string,
    body: Partial<{ name: string; status: string; instructions: string; show_suggestions: boolean; consensus: string }>,
  ) => api.patch<LabelingProject>(`/labeling/projects/${enc(id)}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/labeling/projects/${enc(id)}`).then((r) => r.data),
  members: (id: string) =>
    api.get<LabelingMember[]>(`/labeling/projects/${enc(id)}/members`).then((r) => r.data),
  putMember: (id: string, userId: string, role: 'annotator' | 'reviewer') =>
    api.put(`/labeling/projects/${enc(id)}/members/${enc(userId)}`, { role }).then((r) => r.data),
  removeMember: (id: string, userId: string) =>
    api.delete<void>(`/labeling/projects/${enc(id)}/members/${enc(userId)}`).then((r) => r.data),
  next: (id: string) =>
    api
      .get<{ item: LabelingItem | null; assigned_left: number; done_by_me: number }>(
        `/labeling/projects/${enc(id)}/next`,
      )
      .then((r) => r.data),
  answer: (id: string, itemId: string, body: { label?: LabelValue; skip?: boolean; seconds?: number }) =>
    api
      .post<{ status: ItemStatus; item_id: string; retrained: boolean }>(
        `/labeling/projects/${enc(id)}/items/${enc(itemId)}/answer`,
        body,
      )
      .then((r) => r.data),
  imageUrl: (id: string, itemId: string) =>
    `/api/v1/labeling/projects/${enc(id)}/items/${enc(itemId)}/image`,
  review: (id: string, status: string, offset = 0, limit = 20) =>
    api
      .get<{ total: number; offset: number; items: LabelingItem[] }>(
        `/labeling/projects/${enc(id)}/review`,
        { params: { status, offset, limit } },
      )
      .then((r) => r.data),
  adjudicate: (id: string, itemId: string, label: LabelValue, note?: string) =>
    api
      .post<LabelingItem>(`/labeling/projects/${enc(id)}/items/${enc(itemId)}/adjudicate`, { label, note })
      .then((r) => r.data),
  progress: (id: string) =>
    api.get<LabelingProgress>(`/labeling/projects/${enc(id)}/progress`).then((r) => r.data),
  prelabel: (
    id: string,
    body:
      | { kind: 'model'; deployment_id: string }
      | { kind: 'llm'; extract_job_id: string }
      | { kind: 'import'; rows: { ordinal: number; label: LabelValue; confidence?: number }[] },
  ) => api.put<PrelabelInfo>(`/labeling/projects/${enc(id)}/prelabels`, body).then((r) => r.data),
  clearPrelabels: (id: string) =>
    api.delete<void>(`/labeling/projects/${enc(id)}/prelabels`).then((r) => r.data),
  acceptPrelabels: (id: string, min_confidence: number) =>
    api
      .post<{ accepted: number }>(`/labeling/projects/${enc(id)}/prelabels/accept`, { min_confidence })
      .then((r) => r.data),
  activeLearning: (id: string) =>
    api.get<ActiveLearningState>(`/labeling/projects/${enc(id)}/active-learning`).then((r) => r.data),
  configureActiveLearning: (id: string, body: { enabled: boolean; every: number; measure: string }) =>
    api.put<ActiveLearningState>(`/labeling/projects/${enc(id)}/active-learning`, body).then((r) => r.data),
  runActiveLearning: (id: string, measure: string) =>
    api
      .post<ActiveLearningState>(`/labeling/projects/${enc(id)}/active-learning/run`, { measure })
      .then((r) => r.data),
  exportLabels: (id: string, body: { column?: string; only_labeled: boolean; name?: string }) =>
    api
      .post<ExportRecord & { columns: string[] }>(`/labeling/projects/${enc(id)}/export`, body)
      .then((r) => r.data),
};
