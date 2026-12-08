/** Pure helpers of the company login of an MCP server (OAuth): what the server answers when asked "do you want a login?",
 *  which scopes the admin accepts, the state of the login on a connection and how the screen reads the return from the
 *  authorization server. No React, no network. The tokens never reach the browser: only the state does. */
import type { Connection } from "./types";

/** What POST /connections/mcp/oauth/detect answers. */
export interface OAuthProbe {
  /** The server asks for a login (otherwise it takes a key, or nothing). */
  required: boolean;
  /** Host of the authorization server: who will log the admin in. */
  issuer_host?: string;
  scopes_supported?: string[];
  recommended_scopes?: string[];
  /** The app can register itself at the authorization server; otherwise the admin gives a client id. */
  can_register: boolean;
}

/** The scopes ticked when the admin first sees them: the ones the server asks for, else none. Never "everything". */
export const defaultScopes = (p: OAuthProbe): string[] => [...(p.recommended_scopes ?? [])];

/** Every scope the admin can tick: what the server advertises plus what it asks for. */
export function offeredScopes(p: OAuthProbe): string[] {
  return [...new Set([...(p.recommended_scopes ?? []), ...(p.scopes_supported ?? [])])];
}

export const toggleScope = (picked: string[], scope: string): string[] => (picked.includes(scope) ? picked.filter((s) => s !== scope) : [...picked, scope]);

export type OAuthErrCode = "client_required" | "no_scopes";
/** The login can start when there is something to ask for and, without dynamic registration, a client id. */
export function oauthDraftError(p: OAuthProbe, scopes: string[], clientId: string): OAuthErrCode | undefined {
  if (!p.can_register && !clientId.trim()) return "client_required";
  if (scopes.length === 0 && (p.recommended_scopes?.length ?? 0) > 0) return "no_scopes";
  return undefined;
}

export const isOAuthMcp = (c: Pick<Connection, "provider" | "source">): boolean => c.provider === "mcp" && c.source?.auth?.style === "oauth";

export type LoginState = "not_started" | "connected" | "reauth" | "failed" | "off";
/** Where the login of a connection stands, for the drawer and the card. */
export function loginState(c: Pick<Connection, "status" | "credential" | "provider" | "source">): LoginState {
  if (!isOAuthMcp(c)) return "off";
  if (c.status === "needs_reauth") return "reauth";
  if (c.status === "error") return "failed";
  if (c.status === "active") return "connected";
  return "not_started";
}

/** The button of the login: first time, or again when it needs the admin. */
export const loginAction = (s: LoginState): "connect" | "reconnect" | null =>
  s === "not_started" ? "connect" : s === "reauth" || s === "failed" || s === "connected" ? "reconnect" : null;

const KNOWN_REASONS = new Set([
  "reauth_required", "consent_denied", "oauth_unavailable", "state_corrupt", "vault_error", "scope_overreach", "no_refresh_token", "oauth_invalid_grant",
  "oauth_token_failed", "oauth_unreachable", "address_not_allowed", "provider_error",
]);
/** i18n key of a stored reason of a failed or lost login (never the raw code on screen). */
export const reasonKey = (reason: string | undefined): string => `mcpoauth.reason.${reason && KNOWN_REASONS.has(reason) ? reason : "other"}`;

/** Stable code of a failed detect or create -> the i18n key suffix shown to the admin. */
export function oauthErrorKey(code: string): string {
  switch (code) {
    case "oauth_not_required": return "notRequired";
    case "oauth_discovery_failed": return "discovery";
    case "oauth_insecure_url": return "insecure";
    case "oauth_pkce_unsupported": return "pkce";
    case "oauth_client_required": return "clientRequired";
    case "oauth_registration_failed": return "registration";
    case "oauth_resource_mismatch": return "mismatch";
    case "oauth_unreachable": case "connection_unavailable": return "unreachable";
    case "address_not_allowed": return "blocked";
    case "oauth_response_too_large": return "tooLarge";
    case "oauth_not_configured": return "notConfigured";
    case "discover_rate_limited": return "rateLimited";
    case "kek_missing": return "noVault";
    case "invalid": case "invalid_args": return "badUrl";
    default: return "failed";
  }
}

export interface LoginReturn { id: string; ok: boolean; reason: string }
/** The address the browser lands on after the authorization server: `?connection=<id>&connected=1` or `&error=<reason>`. */
export function loginReturn(search: string): LoginReturn | null {
  const q = new URLSearchParams(search);
  const id = q.get("connection");
  if (!id) return null;
  if (q.get("connected")) return { id, ok: true, reason: "" };
  const reason = q.get("error");
  return reason ? { id, ok: false, reason } : null;
}
