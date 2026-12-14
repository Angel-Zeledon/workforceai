/**
 * The bell, the inbox, the activity feeds, what you follow, and the one approvals list
 * (services/api `api/inbox.py`, `api/approvals_inbox.py`).
 */

import { api } from './client';

const enc = encodeURIComponent;

export type InboxCategory = 'mention' | 'approval' | 'failure' | 'request' | 'watch' | 'system';
export const INBOX_CATEGORIES: readonly InboxCategory[] = [
  'mention',
  'approval',
  'failure',
  'request',
  'watch',
  'system',
];
export type Severity = 'info' | 'warning' | 'error';
export type DigestMode = 'off' | 'instant' | 'daily';
export type WatchLevel = 'all' | 'failures' | 'mute';

export interface ActivityActor {
  id: string;
  name: string;
}

/** One event, as the feeds and the inbox show it. */
export interface ActivityEvent {
  id: string;
  workspace_id: string;
  project_id: string | null;
  verb: string;
  category: InboxCategory;
  severity: Severity;
  summary: string | null;
  entity_kind: string | null;
  entity_id: string | null;
  entity_name: string | null;
  link: string | null;
  actor: ActivityActor | null;
  actor_label: string | null;
  created_at: string | null;
}

export interface InboxItem extends ActivityEvent {
  event_id: string;
  reason: string;
  read: boolean;
}

export interface InboxPage {
  items: InboxItem[];
  unread: number;
  next_before: string | null;
}

export interface ActivityPage {
  items: ActivityEvent[];
  next_before: string | null;
}

export interface WatchState {
  watching: boolean;
  level: WatchLevel | null;
  implicit: boolean;
}

export interface EntityActivityPage extends ActivityPage {
  watch: WatchState;
  workspace_id: string;
}

export interface ChannelSwitches {
  in_app: boolean;
  email: boolean;
}

export interface InboxPreferences {
  digest: DigestMode;
  channels: Record<InboxCategory, ChannelSwitches>;
  categories: InboxCategory[];
  email_enabled: boolean;
}

export interface Watch {
  id: string;
  workspace_id: string;
  entity_kind: string;
  entity_id: string;
  entity_name: string | null;
  level: WatchLevel;
  created_at: string | null;
}

export interface WatchInput {
  workspace_id: string;
  entity_kind: string;
  entity_id: string;
  entity_name?: string | null;
  level?: WatchLevel;
}

export interface InboxRouteRead {
  id: string;
  workspace_id: string;
  name: string;
  destination: { id: string; name: string; kind: string; enabled: boolean } | null;
  categories: InboxCategory[];
  min_severity: Severity;
  enabled: boolean;
  sent_count: number;
  last_sent_at: string | null;
  last_status: string | null;
  last_error: string | null;
  created_at: string | null;
}

export interface InboxRouteInput {
  name: string;
  destination_id: string;
  categories: InboxCategory[];
  min_severity: Severity;
  enabled?: boolean;
}

export interface ApprovalAction {
  action: 'approve' | 'reject';
  method: 'POST';
  /** Relative to the API root: the route that already decides this kind of approval. */
  path: string;
  body: Record<string, unknown>;
  needs_reason: boolean;
}

export interface ApprovalPerson {
  id: string;
  name: string;
  email: string;
}

export interface ApprovalItem {
  id: string;
  kind: string;
  native_id: string;
  title: string;
  detail: string | null;
  state: string;
  severity: Severity;
  requested_by: ApprovalPerson | null;
  requested_at: string | null;
  entity_kind: string | null;
  entity_id: string | null;
  link: string | null;
  can_decide: boolean;
  mine: boolean;
  actions: ApprovalAction[];
}

export interface ApprovalsInbox {
  items: ApprovalItem[];
  counts: Record<string, number>;
  to_decide: number;
  errors: string[];
  kinds: string[];
}

export const inboxApi = {
  list: (params: { workspace_id?: string; unread?: boolean; category?: InboxCategory; before?: string; limit?: number }) =>
    api.get<InboxPage>('/me/inbox', { params }).then((r) => r.data),
  unreadCount: (workspace_id?: string) =>
    api.get<{ unread: number }>('/me/inbox/unread-count', { params: { workspace_id } }).then((r) => r.data.unread),
  markRead: (body: { ids?: string[]; all?: boolean; workspace_id?: string; read?: boolean }) =>
    api.post<{ changed: number; unread: number }>('/me/inbox/read', body).then((r) => r.data),
  preferences: () => api.get<InboxPreferences>('/me/inbox/preferences').then((r) => r.data),
  savePreferences: (body: { digest?: DigestMode; channels?: Partial<Record<InboxCategory, Partial<ChannelSwitches>>> }) =>
    api.put<InboxPreferences>('/me/inbox/preferences', body).then((r) => r.data),

  watches: (workspace_id?: string) =>
    api.get<Watch[]>('/me/watches', { params: { workspace_id } }).then((r) => r.data),
  watch: (body: WatchInput) => api.put<Watch>('/me/watches', body).then((r) => r.data),
  unwatch: (kind: string, id: string) => api.delete<void>(`/me/watches/${enc(kind)}/${enc(id)}`).then((r) => r.data),

  workspaceActivity: (wsId: string, params: { project_id?: string; category?: InboxCategory; before?: string; limit?: number }) =>
    api.get<ActivityPage>(`/workspaces/${enc(wsId)}/activity`, { params }).then((r) => r.data),
  projectActivity: (projectId: string, params: { category?: InboxCategory; before?: string; limit?: number }) =>
    api.get<ActivityPage>(`/projects/${enc(projectId)}/activity`, { params }).then((r) => r.data),
  entityActivity: (kind: string, id: string, params: { workspace_id?: string; before?: string; limit?: number }) =>
    api.get<EntityActivityPage>(`/activity/entities/${enc(kind)}/${enc(id)}`, { params }).then((r) => r.data),

  routes: {
    list: (wsId: string) => api.get<InboxRouteRead[]>(`/workspaces/${enc(wsId)}/inbox-routes`).then((r) => r.data),
    create: (wsId: string, body: InboxRouteInput) =>
      api.post<InboxRouteRead>(`/workspaces/${enc(wsId)}/inbox-routes`, body).then((r) => r.data),
    patch: (id: string, body: Partial<InboxRouteInput>) =>
      api.patch<InboxRouteRead>(`/inbox-routes/${enc(id)}`, body).then((r) => r.data),
    remove: (id: string) => api.delete<void>(`/inbox-routes/${enc(id)}`).then((r) => r.data),
    test: (id: string) =>
      api.post<{ status: string; error_code: string | null }>(`/inbox-routes/${enc(id)}/test`).then((r) => r.data),
  },
};

export const approvalsInboxApi = {
  list: (wsId: string, kind?: string) =>
    api.get<ApprovalsInbox>(`/workspaces/${enc(wsId)}/approvals-inbox`, { params: { kind } }).then((r) => r.data),
  /** Run one action of an item: the request goes to the route that already owns that decision. */
  act: (action: ApprovalAction, body: Record<string, unknown>) =>
    api.post<unknown>(action.path, body).then((r) => r.data),
};
