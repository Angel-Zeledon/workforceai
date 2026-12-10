/** Pure helpers of the MCP server form ("Servidor MCP"): draft <-> ApiSource and the same URL rules as the server (https
 *  only, plain http just for localhost). No React, no network, never touches the key. */
import type { OAuthProbe } from "./mcpOauth";
import type { ApiAuthStyle, ApiSource, McpToolDef } from "./types";

export const MCP = "mcp";
export const MCP_LIMITS = { description: 500, authName: 100, tools: 100 } as const;
const AUTH_NAME_RE = /^[A-Za-z0-9_.~-]+$/;
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);

export interface McpDraft {
  base_url: string;
  auth_style: Extract<ApiAuthStyle, "bearer" | "header">;
  auth_name: string;
  description: string;
  no_key: boolean;
  /** "": the server is reached over the internet (https). Otherwise the id of the company connector that carries the calls to its INTERNAL address. */
  connector_id: string;
  /** what discovery found, with the admin's read-only marks; empty until "Discover tools" ran. */
  tools: McpToolDef[];
  /** How the server lets the company in: a pasted key (default) or a company login (OAuth, found by "detect"). */
  login: "key" | "oauth";
  /** What detecting the server answered (null until it ran). */
  probe: OAuthProbe | null;
  /** The scopes the admin accepts to ask for (login oauth only). */
  oauth_scopes: string[];
  /** Client id of an app registered by hand, when the server cannot register one by itself. */
  oauth_client_id: string;
  /** Optional ERP profile id ("" = none). */
  profile: string;
}
export type McpErrCode = "base_url_required" | "base_url_scheme" | "base_url_invalid" | "auth_name_required" | "auth_name_invalid" | "description_too_long" | "no_tools";
/** connector_id while the person chose "through a connector" but has not picked one yet. */
export const PENDING_CONNECTOR = "pending";
export interface McpErrors { connector?: "connector_required"; base_url?: McpErrCode; auth_name?: McpErrCode; description?: McpErrCode; tools?: McpErrCode }

export const emptyMcpDraft = (): McpDraft => ({ base_url: "", auth_style: "bearer", auth_name: "", description: "", no_key: false, connector_id: "", tools: [], login: "key", probe: null, oauth_scopes: [], oauth_client_id: "", profile: "" });

export function mcpUrlError(raw: string, viaConnector = false): McpErrCode | undefined {
  const v = raw.trim();
  if (viaConnector) { // an internal address: plain http and any host are normal, the connector's own list decides
    if (!v) return "base_url_required";
    if (/\s/.test(v)) return "base_url_invalid";
    let u: URL;
    try { u = new URL(v); } catch { return /^[a-z][a-z0-9+.-]*:\/\//i.test(v) ? "base_url_invalid" : "base_url_scheme"; }
    if (u.protocol !== "https:" && u.protocol !== "http:") return "base_url_scheme";
    return u.username || u.password || u.search || u.hash ? "base_url_invalid" : undefined;
  }
  if (!v) return "base_url_required";
  if (/\s/.test(v)) return "base_url_invalid";
  let u: URL;
  try { u = new URL(v); } catch { return /^[a-z][a-z0-9+.-]*:\/\//i.test(v) ? "base_url_invalid" : "base_url_scheme"; }
  if (u.protocol === "https:") return u.username || u.password || u.search || u.hash ? "base_url_invalid" : undefined;
  if (u.protocol === "http:" && LOCAL_HOSTS.has(u.hostname.toLowerCase())) return u.username || u.password || u.search || u.hash ? "base_url_invalid" : undefined;
  return "base_url_scheme";
}

export function validateMcp(d: McpDraft, opts: { needTools?: boolean } = {}): McpErrors {
  const e: McpErrors = {};
  if (d.connector_id === PENDING_CONNECTOR) e.connector = "connector_required";
  const url = mcpUrlError(d.base_url, !!d.connector_id);
  if (url) e.base_url = url;
  if (d.auth_style === "header" && d.login !== "oauth") {
    const n = d.auth_name.trim();
    if (!n) e.auth_name = "auth_name_required";
    else if (!AUTH_NAME_RE.test(n) || n.length > MCP_LIMITS.authName) e.auth_name = "auth_name_invalid";
  }
  if ([...d.description].length > MCP_LIMITS.description) e.description = "description_too_long";
  if (opts.needTools && d.tools.length === 0) e.tools = "no_tools";
  return e;
}
export const hasMcpErrors = (e: McpErrors) => Object.keys(e).length > 0;

/** The source of a server with a company login: no key and no tools yet (they are listed after the login); the server
 *  discovers the addresses itself, the browser only says which scopes the admin accepts. */
export function oauthSource(baseUrl: string, scopes: string[], description: string): ApiSource {
  const src: ApiSource = { base_url: baseUrl.trim(), auth: { style: "oauth" }, oauth: { scopes } };
  if (description.trim()) src.description = description.trim();
  return src;
}

/** The source sent to the server. Tool descriptions are kept (the admin sees them again later); the server trims them. */
export function draftToMcpSource(d: McpDraft): ApiSource {
  const src = draftToSource(d);
  if (d.profile) src.profile = d.profile;
  return src;
}
function draftToSource(d: McpDraft): ApiSource {
  if (d.login === "oauth") return oauthSource(d.base_url, d.oauth_scopes, d.description); // tools are listed after the login
  const auth = d.auth_style === "header" ? { style: d.auth_style, name: d.auth_name.trim() } : { style: "bearer" as const };
  const src: ApiSource = { base_url: d.base_url.trim(), auth, tools: d.tools.map((t) => ({ name: t.name, description: t.description ?? "", params: t.params ?? [], read_only: !!t.read_only, ...(t.hash ? { hash: t.hash } : {}) })) };
  if (d.description.trim()) src.description = d.description.trim();
  if (d.no_key) src.no_key = true;
  if (d.connector_id && d.connector_id !== PENDING_CONNECTOR) src.connector_id = d.connector_id;
  return src;
}

/** Marks every tool of `found` the admin had already marked (same name) when the list is discovered again. */
export function mergeDiscovered(found: McpToolDef[], before: McpToolDef[]): McpToolDef[] {
  const was = new Map(before.map((t) => [t.name, !!t.read_only]));
  return found.map((t) => ({ ...t, read_only: was.get(t.name) ?? false }));
}

export const setReadOnly = (tools: McpToolDef[], name: string, on: boolean): McpToolDef[] => tools.map((t) => (t.name === name ? { ...t, read_only: on } : t));
export const readOnlyCount = (tools: McpToolDef[]) => tools.filter((t) => t.read_only).length;
export const actionCount = (tools: McpToolDef[]) => tools.length - readOnlyCount(tools);

/** Which connections the wizard creates: one for reading (the read-only tools) and/or one for actions (every call approved). */
export function mcpCapabilities(wantRead: boolean, wantAct: boolean): string[][] {
  const out: string[][] = [];
  if (wantRead) out.push(["mcp.read"]);
  if (wantAct) out.push(["mcp.act"]);
  return out;
}

/** Stable error code of a failed discovery -> the i18n key suffix shown to the admin. */
export function discoverErrorKey(code: string): string {
  switch (code) {
    case "reauth_required": return "keyRejected";
    case "insufficient_scope": return "keyNoAccess";
    case "address_not_allowed": return "addressBlocked";
    case "response_too_large": return "tooLarge";
    case "invalid": case "invalid_args": return "badUrl";
    case "discover_rate_limited": return "rateLimited";
    case "connection_unavailable": return "unreachable";
    case "mcp_protocol_error": return "notMcp";
    case "not_found": return "notFound";
    default: return "failed";
  }
}

/** Tools of a connection that its capabilities can reach: the read-only ones for mcp.read, the others for mcp.act. */
export function toolsForCaps(tools: McpToolDef[], caps: string[]): McpToolDef[] {
  const read = caps.includes("mcp.read"), act = caps.includes("mcp.act");
  return tools.filter((t) => (t.read_only ? read : act));
}

/** What a grant keeps in resource_scope.tools: nothing (all the tools) when the pick is "all" or covers every available
 *  tool, otherwise the picked names that are still available. null = "all". */
export function scopeTools(picked: string[] | null, available: McpToolDef[]): string[] {
  if (picked === null) return [];
  const names = new Set(available.map((t) => t.name));
  const keep = picked.filter((n) => names.has(n));
  return keep.length >= names.size ? [] : keep.sort();
}

/** The pick shown for a saved grant: its subset, or null (all) when it has none. */
export const pickedFromGrant = (tools: unknown): string[] | null => (Array.isArray(tools) && tools.length > 0 ? tools.map(String) : null);

/** Toggles one tool of the pick (from "all" it becomes every other tool). */
export function togglePicked(picked: string[] | null, available: McpToolDef[], name: string): string[] {
  const cur = picked ?? available.map((t) => t.name);
  return cur.includes(name) ? cur.filter((n) => n !== name) : [...cur, name];
}

/** What re-discovering a connection's server gives the drawer: the live tools with the saved marks and flags, and the saved
 *  tools the server no longer lists. */
export interface McpRediscovery { tools: McpToolDef[]; missing: string[] }

export const readOnlyNames = (tools: McpToolDef[]): string[] => tools.filter((t) => t.read_only).map((t) => t.name).sort();
export const changedTools = (tools: McpToolDef[]): McpToolDef[] => tools.filter((t) => t.changed);

/** Names whose read-only mark differs between two lists (both directions). */
export function readOnlyDiff(saved: McpToolDef[], edited: McpToolDef[]): string[] {
  const was = new Map(saved.map((t) => [t.name, !!t.read_only]));
  return edited.filter((t) => (was.get(t.name) ?? false) !== !!t.read_only).map((t) => t.name).sort();
}

/** The drawer needs the admin's confirmation when something differs from what was saved: a mark moved, a tool changed,
 *  appeared or disappeared. */
export function needsConfirm(saved: McpToolDef[], edited: McpToolDef[], missing: string[]): boolean {
  return readOnlyDiff(saved, edited).length > 0 || edited.some((t) => t.changed || t.new) || missing.length > 0;
}
