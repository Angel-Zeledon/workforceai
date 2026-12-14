/** Access groups and the access list of one resource ("who has access"). */
import { api } from '@/api/client';

export type AccessKind =
  | 'dashboard'
  | 'query'
  | 'pivot'
  | 'semantic_model'
  | 'agent'
  | 'workflow'
  | 'notebook'
  | 'data_source';
export type AccessRole = 'viewer' | 'editor' | 'owner';
export type PrincipalType = 'user' | 'group' | 'idp_group';

export interface AccessGrant {
  id: string;
  principal_type: PrincipalType;
  principal_id: string;
  principal: string | null;
  role: AccessRole;
  granted_by: string | null;
  created_at: string;
  members: number | null;
}

export interface AccessPerson {
  user_id: string;
  name: string;
  email: string;
  workspace_role: string;
  level: AccessRole;
  via: { source: string; level: AccessRole }[];
}

export interface AccessReport {
  kind: AccessKind;
  resource_id: string;
  workspace_id: string;
  visibility: 'workspace' | 'restricted';
  owner: { user_id: string; name: string; email: string } | null;
  grants: AccessGrant[];
  people: AccessPerson[];
  truncated: boolean;
  public_links: { share_links: number; embed_tokens: number };
  my_level?: AccessRole;
  can_manage?: boolean;
  limited?: boolean;
}

export interface AccessGroup {
  id: string;
  name: string;
  description: string | null;
  member_count: number;
  created_at: string;
  members?: { user_id: string; name: string; email: string }[];
}

export interface AccessGroupList {
  items: AccessGroup[];
  idp_groups: { id: string; name: string; member_count: number }[];
  used: number;
}

const ws = (id: string) => `/workspaces/${id}`;
const res = (id: string, kind: AccessKind, rid: string) => `${ws(id)}/resources/${kind}/${rid}/access`;

export interface AccessSettings {
  default_visibility: 'workspace' | 'restricted';
}

export const accessApi = {
  settings: (workspace_id: string) =>
    api.get<AccessSettings>(`${ws(workspace_id)}/access-settings`).then((r) => r.data),
  saveSettings: (workspace_id: string, body: AccessSettings) =>
    api.put<AccessSettings>(`${ws(workspace_id)}/access-settings`, body).then((r) => r.data),
  get: (workspace_id: string, kind: AccessKind, rid: string) =>
    api.get<AccessReport>(res(workspace_id, kind, rid)).then((r) => r.data),
  setVisibility: (workspace_id: string, kind: AccessKind, rid: string, visibility: 'workspace' | 'restricted') =>
    api.put<AccessReport>(`${res(workspace_id, kind, rid)}/visibility`, { visibility }).then((r) => r.data),
  grant: (
    workspace_id: string,
    kind: AccessKind,
    rid: string,
    body: { principal_type: PrincipalType; principal_id: string; role: AccessRole },
  ) => api.post<AccessReport>(`${res(workspace_id, kind, rid)}/grants`, body).then((r) => r.data),
  revoke: (workspace_id: string, kind: AccessKind, rid: string, grant_id: string) =>
    api.delete<AccessReport>(`${res(workspace_id, kind, rid)}/grants/${grant_id}`).then((r) => r.data),
  transfer: (workspace_id: string, kind: AccessKind, rid: string, user_id: string) =>
    api.put<AccessReport>(`${res(workspace_id, kind, rid)}/owner`, { user_id }).then((r) => r.data),
  groups: (workspace_id: string) =>
    api.get<AccessGroupList>(`${ws(workspace_id)}/access-groups`).then((r) => r.data),
  group: (workspace_id: string, id: string) =>
    api.get<AccessGroup>(`${ws(workspace_id)}/access-groups/${id}`).then((r) => r.data),
  createGroup: (workspace_id: string, body: { name: string; description?: string | null; user_ids?: string[] }) =>
    api.post<AccessGroup>(`${ws(workspace_id)}/access-groups`, body).then((r) => r.data),
  renameGroup: (workspace_id: string, id: string, body: { name?: string; description?: string | null }) =>
    api.patch<AccessGroup>(`${ws(workspace_id)}/access-groups/${id}`, body).then((r) => r.data),
  deleteGroup: (workspace_id: string, id: string) =>
    api.delete<void>(`${ws(workspace_id)}/access-groups/${id}`).then((r) => r.data),
  addMember: (workspace_id: string, id: string, user_id: string) =>
    api.post<AccessGroup>(`${ws(workspace_id)}/access-groups/${id}/members`, { user_id }).then((r) => r.data),
  removeMember: (workspace_id: string, id: string, user_id: string) =>
    api.delete<AccessGroup>(`${ws(workspace_id)}/access-groups/${id}/members/${user_id}`).then((r) => r.data),
};
