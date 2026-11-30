/** Pure helpers of the MCP server form ("Servidor MCP"): draft <-> ApiSource and the same URL rules as the server (https
 *  only, plain http just for localhost). No React, no network, never touches the key. */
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
  /** what discovery found, with the admin's read-only marks; empty until "Discover tools" ran. */
  tools: McpToolDef[];
}
export type McpErrCode = "base_url_required" | "base_url_scheme" | "base_url_invalid" | "auth_name_required" | "auth_name_invalid" | "description_too_long" | "no_tools";
export interface McpErrors { base_url?: McpErrCode; auth_name?: McpErrCode; description?: McpErrCode; tools?: McpErrCode }

export const emptyMcpDraft = (): McpDraft => ({ base_url: "", auth_style: "bearer", auth_name: "", description: "", no_key: false, tools: [] });

export function mcpUrlError(raw: string): McpErrCode | undefined {
  const v = raw.trim();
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
  const url = mcpUrlError(d.base_url);
  if (url) e.base_url = url;
  if (d.auth_style === "header") {
    const n = d.auth_name.trim();
    if (!n) e.auth_name = "auth_name_required";
    else if (!AUTH_NAME_RE.test(n) || n.length > MCP_LIMITS.authName) e.auth_name = "auth_name_invalid";
  }
  if ([...d.description].length > MCP_LIMITS.description) e.description = "description_too_long";
  if (opts.needTools && d.tools.length === 0) e.tools = "no_tools";
  return e;
}
export const hasMcpErrors = (e: McpErrors) => Object.keys(e).length > 0;

/** The source sent to the server. Tool descriptions are kept (the admin sees them again later); the server trims them. */
export function draftToMcpSource(d: McpDraft): ApiSource {
  const auth = d.auth_style === "header" ? { style: d.auth_style, name: d.auth_name.trim() } : { style: "bearer" as const };
  const src: ApiSource = { base_url: d.base_url.trim(), auth, tools: d.tools.map((t) => ({ name: t.name, description: t.description ?? "", params: t.params ?? [], read_only: !!t.read_only })) };
  if (d.description.trim()) src.description = d.description.trim();
  if (d.no_key) src.no_key = true;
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
    case "reauth_required": case "insufficient_scope": return "keyRejected";
    case "address_not_allowed": return "addressBlocked";
    case "response_too_large": return "tooLarge";
    case "invalid": case "invalid_args": return "badUrl";
    default: return "failed";
  }
}
