/** Viewer row security and embed tokens (Settings > Security). */
import { api } from './client';

export type RlsOp = 'eq' | 'in';
export type RlsSubjectType = 'role' | 'user' | 'group' | 'embed';
export type RlsValueSource =
  | { attr: string }
  | { role: true }
  | { user: true }
  | { literal: string[] };

export interface RlsSubject {
  type: RlsSubjectType;
  id: string;
}

export interface RlsPolicy {
  id: string;
  workspace_id: string;
  name: string;
  target_kind: 'data_source' | 'entity';
  target_id: string;
  column: string;
  op: RlsOp;
  value_source: RlsValueSource;
  subjects: RlsSubject[];
  enabled: boolean;
  created_at: string;
}

export interface RlsPolicyWrite {
  name: string;
  target_kind: 'data_source';
  target_id: string;
  column: string;
  op: RlsOp;
  value_source: RlsValueSource;
  subjects: RlsSubject[];
  enabled: boolean;
}

export interface MemberAttributes {
  user_id: string;
  email: string;
  role: string;
  attributes: Record<string, string[]>;
}

/** Workspace roles the server filters. Everyone above them reads the data unfiltered. */
export const FILTERED_ROLES: ReadonlySet<string> = new Set(['viewer', 'service_account', 'annotator']);

export interface RlsPreview {
  protected: boolean;
  /** False for roles that are never filtered: they see every row, whatever the rules say. */
  enforced: boolean;
  role: string;
  attributes: Record<string, string[]>;
  allowed: boolean;
  /** Why the member is refused (`rls_no_policy`, `rls_attribute_missing`, `rls_column_missing`). */
  code: string | null;
  clauses: { column: string; values: string[] }[];
  visible_rows: number | null;
  total_rows: number | null;
}

export interface EmbedTokenRead {
  id: string;
  kind: 'data_source' | 'dashboard';
  object_id: string;
  label: string | null;
  origins: string[];
  attribute_keys: string[];
  created_at: string;
  created_by: string | null;
  expires_at: string;
  revoked_at: string | null;
  status: 'active' | 'expired' | 'revoked';
}

export interface EmbedTokenCreated extends EmbedTokenRead {
  /** Shown once: it cannot be read again. */
  token: string;
  frame_ancestors: string;
}

export interface EmbedTokenWrite {
  kind: 'data_source' | 'dashboard';
  object_id: string;
  origins: string[];
  attrs: Record<string, string[]>;
  ttl_seconds: number;
  label?: string;
}

export const rowSecurityApi = {
  policies: (ws: string) =>
    api.get<RlsPolicy[]>(`/workspaces/${ws}/rls/policies`).then((r) => r.data),
  createPolicy: (ws: string, body: RlsPolicyWrite) =>
    api.post<RlsPolicy>(`/workspaces/${ws}/rls/policies`, body).then((r) => r.data),
  patchPolicy: (id: string, body: Partial<Pick<RlsPolicy, 'enabled'>>) =>
    api.patch<RlsPolicy>(`/rls/policies/${id}`, body).then((r) => r.data),
  deletePolicy: (id: string) => api.delete<void>(`/rls/policies/${id}`).then((r) => r.data),
  attributes: (ws: string) =>
    api.get<MemberAttributes[]>(`/workspaces/${ws}/rls/attributes`).then((r) => r.data),
  setAttributes: (ws: string, userId: string, attributes: Record<string, string[]>) =>
    api
      .put<{ user_id: string; attributes: Record<string, string[]> }>(
        `/workspaces/${ws}/rls/attributes/${userId}`,
        { attributes },
      )
      .then((r) => r.data),
  preview: (ws: string, body: { data_source_id: string; user_id: string }) =>
    api.post<RlsPreview>(`/workspaces/${ws}/rls/preview`, body).then((r) => r.data),
  embedTokens: (ws: string) =>
    api.get<EmbedTokenRead[]>(`/workspaces/${ws}/embed-tokens`).then((r) => r.data),
  createEmbedToken: (ws: string, body: EmbedTokenWrite) =>
    api.post<EmbedTokenCreated>(`/workspaces/${ws}/embed-tokens`, body).then((r) => r.data),
  revokeEmbedToken: (ws: string, id: string) =>
    api.delete<void>(`/workspaces/${ws}/embed-tokens/${id}`).then((r) => r.data),
};

/** `a, b ; c` -> `['a','b','c']` (deduplicated, trimmed, empty dropped). */
export function splitList(text: string): string[] {
  return Array.from(
    new Set(
      text
        .split(/[\n,;]+/)
        .map((s) => s.trim())
        .filter(Boolean),
    ),
  );
}

/** `region=north,south` lines -> `{region: ['north','south']}`. */
export function parseAttributes(text: string): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const line of text.split('\n')) {
    const i = line.indexOf('=');
    if (i < 1) continue;
    const key = line.slice(0, i).trim().toLowerCase();
    const values = splitList(line.slice(i + 1));
    if (key && values.length) out[key] = values;
  }
  return out;
}

export function formatAttributes(attrs: Record<string, string[]>): string {
  return Object.entries(attrs)
    .map(([k, v]) => `${k}=${v.join(', ')}`)
    .join('\n');
}

/** The iframe snippet for an embed page address (the address comes from the dashboard that uses the token). */
export function iframeSnippet(src: string): string {
  const safe = src.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  return `<iframe src="${safe}" width="100%" height="600" style="border:0" referrerpolicy="no-referrer"></iframe>`;
}
