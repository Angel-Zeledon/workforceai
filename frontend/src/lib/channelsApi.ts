import { call } from "./api";

/** Contracts: backend/internal/gmailaddon, backend/internal/publicapi (docs/runbooks/slack-y-gmail.md). */

export interface GmailSettings {
  available?: boolean;
  enabled: boolean; configured: boolean; workspace_domain: string; client_id: string; office_ids: string[]; locale: "es" | "en" | "pt";
  /** department id -> the inbound address of that department («reenviar a tu agente»). */
  inbound: Record<string, string>;
  endpoint_base: string; scopes: string[]; updated_by?: string;
}
export interface GmailInput {
  enabled?: boolean; workspace_domain?: string; client_id?: string; office_ids?: string[]; locale?: string; inbound?: Record<string, string>;
}
export const gmailApi = {
  settings: () => call<GmailSettings>("GET", "/channels/gmail/settings"),
  save: (b: GmailInput) => call<GmailSettings>("PUT", "/channels/gmail/settings", b),
  disconnect: () => call<{ disconnected: boolean }>("DELETE", "/channels/gmail/settings"),
};

export type ApiKind = "live" | "sandbox";
export interface ApiApp {
  id: string; name: string; kind: ApiKind; scopes: string[]; office_ids: string[]; rpm: number; on_behalf: boolean;
  on_behalf_users: string[]; redirect_uris: string[]; key_prefix: string; key_last4: string; created_at: string;
  revoked_at?: string; last_used_at?: string; calls_30d: number;
}
export interface ApiAppInput {
  name: string; kind: ApiKind; scopes: string[]; office_ids: string[]; rpm?: number; on_behalf: boolean; redirect_uris: string[];
}
export interface ApiAppList { items: ApiApp[]; scopes: string[]; max_rpm: number; default_rpm: number }
export const apiAppsApi = {
  list: () => call<ApiAppList>("GET", "/api-apps"),
  create: (b: ApiAppInput) => call<{ app: ApiApp; key: string }>("POST", "/api-apps", b),
  revoke: (id: string) => call<{ revoked: boolean }>("DELETE", `/api-apps/${encodeURIComponent(id)}`),
};

export interface ConsentQuery {
  client_id: string; redirect_uri: string; scope: string; state: string; code_challenge: string; code_challenge_method: string;
}
export const oauthApi = {
  consent: (q: ConsentQuery) => call<{ app_name: string; scopes: string[] }>("GET", `/oauth/consent?${new URLSearchParams(q as unknown as Record<string, string>)}`),
  decide: (q: ConsentQuery, approve: boolean) => call<{ redirect: string }>("POST", "/oauth/authorize", { ...q, approve }),
};
