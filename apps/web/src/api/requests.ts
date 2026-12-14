/** Data-science requests and materialised datasets: typed client for `/requests` and `/materializations`. */
import { api } from '@/api/client';

export type RequestStatus = 'open' | 'accepted' | 'in_progress' | 'delivered' | 'declined' | 'cancelled';
export type RequestPriority = 'low' | 'normal' | 'high' | 'urgent';
export type RequestContextKind = 'question' | 'query' | 'pivot' | 'dashboard' | 'dataset' | 'none';
export type DeliverableKind =
  | 'run'
  | 'experiment'
  | 'registered_model'
  | 'deployment'
  | 'dashboard'
  | 'project'
  | 'data_source'
  | 'query'
  | 'pivot';

export const REQUEST_STATUSES: readonly RequestStatus[] = [
  'open',
  'accepted',
  'in_progress',
  'delivered',
  'declined',
  'cancelled',
];
export const REQUEST_PRIORITIES: readonly RequestPriority[] = ['low', 'normal', 'high', 'urgent'];
export const DELIVERABLE_KINDS: readonly DeliverableKind[] = [
  'registered_model',
  'deployment',
  'run',
  'experiment',
  'dashboard',
  'project',
  'data_source',
  'query',
  'pivot',
];

export interface PersonRef {
  id: string;
  name: string;
}

export interface Deliverable {
  kind: DeliverableKind;
  id: string;
  name: string;
}

export interface RequestEventRow {
  id: string;
  kind: 'comment' | 'status' | 'assign' | 'link' | 'brief' | 'materialize';
  body: string | null;
  meta: Record<string, unknown> | null;
  actor: PersonRef | null;
  created_at: string;
}

export interface DataRequest {
  id: string;
  workspace_id: string;
  number: number;
  title: string;
  question: string;
  target_metric: string | null;
  priority: RequestPriority;
  due_date: string | null;
  overdue: boolean;
  status: RequestStatus;
  requester: PersonRef | null;
  assignee: PersonRef | null;
  context: { kind: RequestContextKind; id: string | null; name: string | null; snapshot?: Record<string, unknown> | null };
  project_id: string | null;
  data_source_id: string | null;
  materialization_id: string | null;
  deliverables: Deliverable[];
  decline_reason: string | null;
  created_at: string;
  updated_at: string;
  accepted_at: string | null;
  delivered_at: string | null;
  closed_at: string | null;
  brief?: string | null;
  brief_by?: 'human' | 'assistant' | 'template' | null;
  events?: RequestEventRow[];
}

export interface RequestList {
  items: DataRequest[];
  total: number;
  counts: Record<RequestStatus, number>;
  usage: { open: number; max: number | null };
}

export interface RequestCreate {
  title: string;
  question: string;
  target_metric?: string | null;
  priority?: RequestPriority;
  due_date?: string | null;
  assignee_id?: string | null;
  context_kind?: RequestContextKind;
  context_id?: string | null;
  context_name?: string | null;
  context?: Record<string, unknown> | null;
}

export interface AcceptBody {
  assignee_id?: string | null;
  create_project?: boolean;
  materialize?: boolean;
  project_name?: string | null;
  brief?: string | null;
}

export interface AcceptResult {
  request: DataRequest;
  setup: {
    project_id: string | null;
    materialization: { id: string; status: string; version: number | null; rows: number } | null;
    materialize_error: { code: string; message: string } | null;
  };
}

export interface TriageUser {
  id: string;
  name: string;
  email: string;
  role: string;
}

export interface BriefDraft {
  brief: string;
  questions: string[];
  source: 'llm' | 'template';
  note: string | null;
}

export interface LinkInput {
  kind: DeliverableKind;
  id: string;
}

const base = (ws: string) => `/workspaces/${ws}/requests`;

export const requestsApi = {
  list: (ws: string, params: { status?: string; mine?: 'any' | 'asked' | 'assigned'; priority?: string; q?: string } = {}) =>
    api.get<RequestList>(base(ws), { params }).then((r) => r.data),
  get: (ws: string, id: string) => api.get<DataRequest>(`${base(ws)}/${id}`).then((r) => r.data),
  create: (ws: string, body: RequestCreate) => api.post<DataRequest>(base(ws), body).then((r) => r.data),
  update: (ws: string, id: string, body: Partial<RequestCreate> & { clear_due_date?: boolean }) =>
    api.patch<DataRequest>(`${base(ws)}/${id}`, body).then((r) => r.data),
  triageUsers: (ws: string) => api.get<TriageUser[]>(`${base(ws)}/triage-users`).then((r) => r.data),
  accept: (ws: string, id: string, body: AcceptBody) =>
    api.post<AcceptResult>(`${base(ws)}/${id}/accept`, body, { timeout: 150_000 }).then((r) => r.data),
  start: (ws: string, id: string) => api.post<DataRequest>(`${base(ws)}/${id}/start`).then((r) => r.data),
  decline: (ws: string, id: string, reason: string) =>
    api.post<DataRequest>(`${base(ws)}/${id}/decline`, { reason }).then((r) => r.data),
  deliver: (ws: string, id: string, body: { links: LinkInput[]; note?: string | null }) =>
    api.post<DataRequest>(`${base(ws)}/${id}/deliver`, body).then((r) => r.data),
  cancel: (ws: string, id: string) => api.post<DataRequest>(`${base(ws)}/${id}/cancel`).then((r) => r.data),
  reopen: (ws: string, id: string) => api.post<DataRequest>(`${base(ws)}/${id}/reopen`).then((r) => r.data),
  assign: (ws: string, id: string, assignee_id: string | null) =>
    api.post<DataRequest>(`${base(ws)}/${id}/assign`, { assignee_id }).then((r) => r.data),
  link: (ws: string, id: string, links: LinkInput[]) =>
    api.post<DataRequest>(`${base(ws)}/${id}/links`, { links }).then((r) => r.data),
  unlink: (ws: string, id: string, kind: string, itemId: string) =>
    api.delete<DataRequest>(`${base(ws)}/${id}/links/${kind}/${itemId}`).then((r) => r.data),
  comment: (ws: string, id: string, body: string) =>
    api.post<DataRequest>(`${base(ws)}/${id}/comments`, { body }).then((r) => r.data),
  saveBrief: (ws: string, id: string, brief: string, by: 'human' | 'assistant' = 'human') =>
    api.put<DataRequest>(`${base(ws)}/${id}/brief`, { brief, by }).then((r) => r.data),
  draftBrief: (ws: string, id: string) =>
    api.post<BriefDraft>(`/llm/workspaces/${ws}/requests/${id}/brief-draft`, undefined, { timeout: 90_000 }).then((r) => r.data),
};

// ---------------------------------------------------------------- materialisation

export type Frequency = 'off' | 'hourly' | 'daily' | 'weekly';

export interface Materialization {
  id: string;
  workspace_id: string;
  name: string;
  source: { kind: 'query' | 'pivot'; id: string; name: string | null };
  params: Record<string, unknown>;
  row_limit: number | null;
  data_source: { id: string; name: string } | null;
  owner: PersonRef | null;
  request_id: string | null;
  schedule: { frequency: Frequency; enabled: boolean; cron: string | null; next_run_at: string | null };
  last: {
    at: string | null;
    status: 'ok' | 'unchanged' | 'held' | 'error' | null;
    error: string | null;
    error_code: string | null;
    version: number | null;
    rows: number | null;
  };
  run_count: number;
  enabled: boolean;
  created_at: string;
  outcome?: { status: string; version: number | null; rows: number; truncated: boolean; held_reason: string | null } | null;
}

export interface MaterializeBody {
  name?: string | null;
  params?: Record<string, unknown>;
  row_limit?: number | null;
  run_now?: boolean;
  frequency?: Frequency;
  hour?: number | null;
  weekday?: number | null;
}

export interface MaterializationList {
  items: Materialization[];
  usage: { used: number; max: number | null; max_rows: number | null };
}

export const materializeApi = {
  fromQuery: (ws: string, queryId: string, body: MaterializeBody) =>
    api
      .post<Materialization>(`/workspaces/${ws}/queries/saved/${queryId}/materialize`, body, { timeout: 150_000 })
      .then((r) => r.data),
  fromPivot: (ws: string, pivotId: string, body: MaterializeBody) =>
    api
      .post<Materialization>(`/workspaces/${ws}/pivots/${pivotId}/materialize`, body, { timeout: 150_000 })
      .then((r) => r.data),
  list: (ws: string, params: { source_kind?: 'query' | 'pivot'; source_id?: string } = {}) =>
    api.get<MaterializationList>(`/workspaces/${ws}/materializations`, { params }).then((r) => r.data),
  run: (ws: string, id: string) =>
    api.post<Materialization>(`/workspaces/${ws}/materializations/${id}/run`, undefined, { timeout: 150_000 }).then((r) => r.data),
  schedule: (ws: string, id: string, body: { frequency: Frequency; hour?: number | null; weekday?: number | null }) =>
    api.put<Materialization>(`/workspaces/${ws}/materializations/${id}/schedule`, body).then((r) => r.data),
  remove: (ws: string, id: string) => api.delete<void>(`/workspaces/${ws}/materializations/${id}`).then((r) => r.data),
  takeOver: (ws: string, id: string) =>
    api.post<Materialization>(`/workspaces/${ws}/materializations/${id}/take-over`).then((r) => r.data),
};
