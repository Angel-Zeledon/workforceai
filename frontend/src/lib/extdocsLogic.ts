/** Documents the company keeps in Microsoft 365 and Google Drive, read where they live (backend/internal/extdocs,
 *  routes in backend/internal/api/extdocs.go). Pure helpers: the screens only present what the server decided. */

export type ExtProvider = "m365" | "google";
export const EXT_PROVIDERS: ExtProvider[] = ["m365", "google"];

export interface ExtConfig {
  tenant_id?: string; client_id?: string; site_ids?: string[]; drive_ids?: string[];
  sync_user?: string; domain?: string; label_ids?: string[];
  auth_mode?: ExtAuthMode; oauth_client_id?: string;
}

/** How people's own permissions are enforced: only the company's app, personal accounts when they exist (default), or only personal accounts. */
export type ExtAuthMode = "app_only" | "prefer" | "required";
export const EXT_AUTH_MODES: ExtAuthMode[] = ["prefer", "required", "app_only"];
/** What one person sees of a source that offers a personal account (GET /extdocs/me). */
export interface ExtPerson { provider: ExtProvider; mode: ExtAuthMode; available: boolean; connected: boolean; account?: string; required: boolean }
/** The outcome the consent screen leaves in the address (?cuenta=...), as the phrase id (drives.me.result.<id>). */
export function consentResult(v: string | null | undefined): "conectada" | "cancelada" | "otra" | "error" | "" {
  return v === "conectada" || v === "cancelada" || v === "otra" || v === "error" ? v : "";
}
export interface ExtLabel { id: string; count: number; allowed: boolean }
export interface ExtSource {
  provider: ExtProvider; connected: boolean; config: ExtConfig;
  last_sync?: string; last_error?: string; syncing: boolean;
  indexed: number; excluded_by_label: number; labels: ExtLabel[];
  auth_mode?: ExtAuthMode; people_connected?: number;
}
export interface ExtDoc { provider: ExtProvider; doc_id: string; name: string; link: string; snippet: string; modified: string }

export type ExtState = "off" | "problem" | "syncing" | "waiting" | "ok";

/** What the card says about a source. */
export function sourceState(s: ExtSource): ExtState {
  if (!s.connected) return "off";
  if (s.last_error) return "problem";
  if (s.syncing) return "syncing";
  if (!s.last_sync) return "waiting";
  return "ok";
}

/** One value per line, or separated by commas or semicolons; trimmed, no repeats, no empties. */
export function splitList(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(/[\n,;]+/)) {
    const v = raw.trim();
    if (v && !out.includes(v)) out.push(v);
  }
  return out;
}

export interface ExtForm {
  tenant_id: string; client_id: string; client_secret: string; sites: string; drives: string;
  sync_user: string; domain: string; service_account_json: string; label_ids: string;
  auth_mode: ExtAuthMode; oauth_client_id: string; oauth_client_secret: string;
}

export const emptyForm = (): ExtForm => ({ tenant_id: "", client_id: "", client_secret: "", sites: "", drives: "", sync_user: "", domain: "", service_account_json: "", label_ids: "", auth_mode: "prefer", oauth_client_id: "", oauth_client_secret: "" });

export function formOf(s: ExtSource | undefined): ExtForm {
  const c = s?.config ?? {};
  return { ...emptyForm(), tenant_id: c.tenant_id ?? "", client_id: c.client_id ?? "", sites: (c.site_ids ?? []).join("\n"), drives: (c.drive_ids ?? []).join("\n"),
    sync_user: c.sync_user ?? "", domain: c.domain ?? "", label_ids: (c.label_ids ?? []).join("\n"),
    auth_mode: c.auth_mode ?? "prefer", oauth_client_id: c.oauth_client_id ?? "" };
}

export type FormProblem = "" | "tenant" | "client" | "secret" | "user" | "key" | "oauth";

/** What is missing before the form can be sent. A saved connection keeps its secret when the field stays empty. */
export function formProblem(p: ExtProvider, f: ExtForm, hasSecret: boolean): FormProblem {
  if (p === "m365") {
    if (!f.tenant_id.trim()) return "tenant";
    if (!f.client_id.trim()) return "client";
    if (!f.client_secret.trim() && !hasSecret) return "secret";
    return "";
  }
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.sync_user.trim())) return "user";
  // «only personal accounts» needs the OAuth client people sign in through (the secret may already be saved)
  if (f.auth_mode === "required" && (!f.oauth_client_id.trim() || (!f.oauth_client_secret.trim() && !hasSecret))) return "oauth";
  const key = f.service_account_json.trim();
  if (!key) return hasSecret ? "" : "key";
  try {
    const j = JSON.parse(key) as { client_email?: unknown; private_key?: unknown };
    return typeof j.client_email === "string" && typeof j.private_key === "string" ? "" : "key";
  } catch { return "key"; }
}

/** The body of PUT /extdocs/{provider}/connection. Empty secrets are left out: the server keeps the saved one. */
export function connectBody(p: ExtProvider, f: ExtForm): Record<string, unknown> {
  if (p === "m365") {
    const b: Record<string, unknown> = { tenant_id: f.tenant_id.trim(), client_id: f.client_id.trim(), site_ids: splitList(f.sites), drive_ids: splitList(f.drives), auth_mode: f.auth_mode };
    if (f.client_secret.trim()) b.client_secret = f.client_secret.trim();
    return b;
  }
  const b: Record<string, unknown> = { sync_user: f.sync_user.trim(), domain: f.domain.trim(), label_ids: splitList(f.label_ids), auth_mode: f.auth_mode, oauth_client_id: f.oauth_client_id.trim() };
  if (f.oauth_client_secret.trim()) b.oauth_client_secret = f.oauth_client_secret.trim();
  if (f.service_account_json.trim()) b.service_account_json = f.service_account_json.trim();
  return b;
}

/** The phrase (drives.err.<id>) for a code of the server or of a failed round. */
export function errorId(code: string | undefined, status?: number): "auth_failed" | "invalid" | "unavailable" | "forbidden" | "notfound" | "account" | "personal_off" | "failed" {
  switch (code) {
    case "extdocs_account": return "account";
    case "extdocs_personal_off": return "personal_off";
    case "extdocs_auth_failed": case "auth_failed": return "auth_failed";
    case "extdocs_invalid": case "invalid": return "invalid";
    case "extdocs_unavailable": case "unavailable": return "unavailable";
    case "not_found": return "notfound";
    case "forbidden": return "forbidden";
  }
  if (status === 403) return "forbidden";
  if (status === 404) return "notfound";
  return "failed";
}

/** Only an https address is opened from a result (a source never gets to send a person anywhere else). */
export function safeLink(url: string): string {
  try {
    const u = new URL(url);
    return u.protocol === "https:" && !u.username && !u.password ? u.toString() : "";
  } catch { return ""; }
}

/** Labels the person must still decide on come first, then by how many documents wait. */
export function labelRows(labels: ExtLabel[]): ExtLabel[] {
  return [...labels].sort((a, b) => Number(a.allowed) - Number(b.allowed) || b.count - a.count || a.id.localeCompare(b.id));
}

/** Shortens a label or group id for a line of text. */
export function shortId(id: string, max = 28): string {
  return id.length <= max ? id : `${id.slice(0, 12)}…${id.slice(-8)}`;
}
