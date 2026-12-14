/**
 * Session handling for AUTH_ENABLED backends.
 *
 * - GET /auth/config decides the mode: disabled (open demo, the app behaves exactly as before) or login.
 * - The access token lives only in memory; every REST call (authFetch) and the WebSocket (?access_token=) use it.
 * - The refresh token lives ONLY in an HttpOnly, SameSite=Strict cookie (path /api/v1/auth) set by the backend:
 *   JavaScript never sees it and nothing is kept in localStorage. A reload restores the session by calling
 *   /auth/refresh (credentials included); the cookie rotates on every call. /auth/refresh and /auth/logout also
 *   send the X-WFAI-CSRF header, which the backend requires (CSRF guard).
 * - Refresh is single-flight and happens shortly before expiry or after a 401.
 */
import { create } from "zustand";
import { API_URL, LEGAL_VERSION, MOCK } from "./config";
import { announcePlanLimit } from "./planLimit";

export type SessionStatus = "loading" | "disabled" | "anonymous" | "authenticated";
export interface SessionUser { id: string; email: string; name: string; /** Set only for trial accounts: when they stop working (ISO). */ trial_expires_at?: string; /** True when the account has a second factor. */ mfa_enabled?: boolean }
/** What the backend offers: e-mail verification for new accounts, and "try it without signing up". */
export interface AuthFlags { verification: boolean; trial: boolean; passwordReset: boolean }
export interface TrialAccount { email: string; password: string; expires_at: string }
export interface OrgRef { org_id: string; role: string; name?: string }

interface SessionPayload {
  access_token: string; expires_at: string;
  user: SessionUser; org_id: string; role: string;
}

interface SessionState {
  flags: AuthFlags;
  status: SessionStatus;
  user: SessionUser | null;
  orgId: string | null;
  role: string | null;
  permissions: string[];
  orgs: OrgRef[];
}

export const useSession = create<SessionState>(() => ({
  flags: { verification: false, trial: false, passwordReset: false },
  status: "loading", user: null, orgId: null, role: null, permissions: [], orgs: [],
}));

/** An auth endpoint error: HTTP status plus the backend error code (e.g. invalid_credentials). */
export class AuthError extends Error {
  constructor(public status: number, public code: string, public fields?: Record<string, string>) {
    super(code);
  }
}

/** Header the backend requires on the cookie-authenticated endpoints (refresh, logout). */
const CSRF_HEADER = "X-WFAI-CSRF";
let access = "";
let accessExp = 0;
let refreshing: Promise<boolean> | null = null;

/** Older builds kept the refresh token here; drop it so no stale secret stays readable by scripts. */
function dropLegacyStore() { try { localStorage.removeItem("aiwos.refresh"); } catch { /* private mode */ } }

async function post<T>(path: string, body: unknown, token?: string): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST", cache: "no-store", credentials: "include",
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: "1", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(body ?? {}),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) throw new AuthError(res.status, data?.error?.code ?? "error", data?.error?.fields);
  return data as T;
}

function adopt(s: SessionPayload) {
  access = s.access_token;
  accessExp = Date.parse(s.expires_at) || Date.now() + 10 * 60_000;
  useSession.setState({ user: s.user, orgId: s.org_id, role: s.role });
}

function clear(status: SessionStatus = "anonymous") {
  access = ""; accessExp = 0;
  useSession.setState({ status, user: null, orgId: null, role: null, permissions: [], orgs: [] });
}

async function loadMe() {
  const res = await fetch(`${API_URL}/auth/me`, { cache: "no-store", credentials: "include", headers: { Authorization: `Bearer ${access}` } });
  if (!res.ok) throw new AuthError(res.status, "me_failed");
  const me = await res.json();
  useSession.setState({
    status: "authenticated", user: me.user, orgId: me.org_id, role: me.role,
    permissions: Array.isArray(me.permissions) ? me.permissions : [], orgs: Array.isArray(me.orgs) ? me.orgs : [],
  });
}

/** Rotates the refresh cookie and returns a new access token (single-flight). false when there is no valid session. */
export function refresh(): Promise<boolean> {
  if (refreshing) return refreshing;
  refreshing = post<SessionPayload>("/auth/refresh", {})
    .then((s) => { adopt(s); return true; })
    .catch((e) => {
      // Only a rejected token ends the session; a network blip keeps it for the next try.
      if (e instanceof AuthError && e.status === 401) clear();
      return false;
    })
    .finally(() => { refreshing = null; });
  return refreshing;
}

let booting: Promise<SessionStatus> | null = null;

/**
 * Decides the mode once at startup: open demo, or login (restoring a stored session when possible).
 * Single-flight: every screen (office, /approvals, auth pages) and authFetch can call it safely.
 */
export function bootstrapAuth(): Promise<SessionStatus> {
  const cur = useSession.getState().status;
  if (cur !== "loading") return Promise.resolve(cur);
  booting ??= decideMode().finally(() => { booting = null; });
  return booting;
}

/** Remembers on this device that the backend asks for a login, so the next start can restore the session without waiting for /auth/config. */
const LOGIN_HINT = "wf.auth.login";
export function loginHint(): boolean { try { return localStorage.getItem(LOGIN_HINT) === "1"; } catch { return false; } }
function setLoginHint(on: boolean) { try { if (on) localStorage.setItem(LOGIN_HINT, "1"); else localStorage.removeItem(LOGIN_HINT); } catch { /* private mode */ } }

async function decideMode(): Promise<SessionStatus> {
  if (MOCK) { useSession.setState({ status: "disabled" }); return "disabled"; }
  let enabled = false;
  // A device that signed in before asks for the session in parallel with the mode (one round trip less before the app
  // shows); its answer is used below instead of asking again.
  const early = loginHint() ? refresh() : null;
  try {
    const res = await fetch(`${API_URL}/auth/config`, { cache: "no-store" });
    // An older backend without the endpoint is an open demo.
    const cfg = res.ok ? await res.json() : null;
    enabled = cfg?.enabled === true;
    if (cfg) setLoginHint(enabled);
    if (cfg?.helpers_enabled === true) void import("./helpers").then((m) => m.useHelpers.getState().setEnabled(true));
    if (enabled) useSession.setState({ flags: { verification: cfg?.verification === true, trial: cfg?.trial === true, passwordReset: cfg?.password_reset === true } });
  } catch { enabled = false; }
  if (!enabled) { useSession.setState({ status: "disabled" }); return "disabled"; }
  dropLegacyStore();
  if (await (early ?? refresh())) {
    try { await loadMe(); return "authenticated"; } catch { /* fall through */ }
  }
  clear();
  return "anonymous";
}

export const authEnabled = () => useSession.getState().status !== "disabled";

/** A sign-in either opens a session or, when the account has a second factor, asks for it first. */
export type SignInResult = { mfaRequired: false; enrollToken?: string } | { mfaRequired: true; token: string };

async function begin(path: string, body: unknown): Promise<SignInResult> {
  const data = await post<SessionPayload & { mfa_required?: boolean; mfa_token?: string; mfa_enrollment_required?: boolean }>(path, body);
  if (data.mfa_required && data.mfa_token) return { mfaRequired: true, token: data.mfa_token };
  // The organization requires two-step verification and this account has none: no session yet, enrol first.
  if (data.mfa_enrollment_required && data.mfa_token) return { mfaRequired: false, enrollToken: data.mfa_token };
  adopt(data);
  await loadMe();
  return { mfaRequired: false };
}

export const login = (email: string, password: string) => begin("/auth/login", { email, password });
export type RegisterResult = { verificationRequired: false } | { verificationRequired: true; email: string; emailSent: boolean };
/** Creates the account. With e-mail verification on there is no session yet: the user must open the link we send. */
export async function register(b: { email: string; password: string; name: string; org_name: string; locale?: string; audience?: string; profession?: string; team_name?: string; join?: boolean; accept_terms?: boolean; legal_version?: string }): Promise<RegisterResult> {
  const data = await post<SessionPayload & { verification_required?: boolean; email?: string; email_sent?: boolean }>("/auth/register", b);
  if (data.verification_required) return { verificationRequired: true, email: data.email ?? b.email, emailSent: data.email_sent === true };
  adopt(data);
  await loadMe();
  return { verificationRequired: false };
}
/** Opens the session of the account whose verification link was followed. */
export const verifyEmail = (token: string) => begin("/auth/verify", { token });
/** Asks for a new verification link; the answer never says whether the address exists. */
export const resendVerification = (email: string, locale?: string) => post<Record<string, never>>("/auth/verify/resend", { email, locale });
/** Mints a throwaway account ("try it without signing up"); the password is shown once and never retrievable. */
export const createTrial = (locale?: string) => post<TrialAccount>("/auth/trial", { locale, accept_terms: true, legal_version: LEGAL_VERSION });
export const acceptInvitation = (b: { token: string; password: string; name?: string }) => begin("/auth/invitations/accept", { ...b, accept_terms: true, legal_version: LEGAL_VERSION });

/** Second step of a sign-in: a code from the authenticator app, or a recovery code. */
export const verifyMfa = (token: string, code: string) => begin("/auth/mfa/verify", { mfa_token: token, code });

/** Finishes a single sign-in: redeems the one-time code the identity provider flow left in the login URL. */
export const ssoExchange = (code: string) => begin("/auth/sso/exchange", { code });

/** Forced enrolment (the organization requires two-step verification), done with the token login returned, before any session. */
export const mfaEnrollSetup = (token: string) => post<MfaSetup>("/auth/mfa/enroll/setup", { mfa_token: token });
/** Confirms the first code: opens the session login withheld and returns the recovery codes (shown only this once). */
export async function mfaEnrollEnable(token: string, code: string): Promise<string[]> {
  const r = await post<{ session: SessionPayload; recovery_codes: string[] }>("/auth/mfa/enroll/enable", { mfa_token: token, code });
  adopt(r.session);
  await loadMe();
  return r.recovery_codes;
}

/** E-mails a reset link; the answer never says whether the address has an account. */
export const forgotPassword = (email: string, locale?: string) => post<Record<string, never>>("/auth/password/forgot", { email, locale });
/** Sets a new password with the link's token. It does not sign anyone in. */
export const resetPassword = (token: string, password: string) => post<Record<string, never>>("/auth/password/reset", { token, password });

/** Two-factor enrolment (signed in). */
export interface MfaSetup { secret: string; otpauth_uri: string }
export async function mfaSetup(): Promise<MfaSetup> { return post<MfaSetup>("/auth/mfa/setup", {}, await accessToken()); }
/** Confirms the first code and returns the recovery codes, which are shown only this once. */
export async function mfaEnable(code: string): Promise<string[]> {
  const r = await post<{ recovery_codes: string[] }>("/auth/mfa/enable", { code }, await accessToken());
  await loadMe();
  return r.recovery_codes;
}
export async function mfaDisable(password: string, code: string): Promise<void> {
  await post("/auth/mfa/disable", { password, code }, await accessToken());
  await loadMe();
}
/** Ends the session on every device (the current one included). */
export async function logoutEverywhere() {
  const tok = await accessToken();
  wipeDrafts();
  clear();
  try { await post("/auth/logout-all", {}, tok); } catch { /* already gone */ }
}

/** The offline drafts of the frontline view never outlive the session that wrote them (lib/outbox.ts). */
function wipeDrafts() { void import("./outbox").then((m) => m.clearOutbox()).catch(() => undefined); }

export async function logout() {
  wipeDrafts();
  clear();
  // The backend revokes the token family and clears the cookie.
  try { await post("/auth/logout", {}); } catch { /* already gone */ }
}

/** Opens a session in another organization of the user and reloads the app with that tenant's data. */
export async function switchOrg(orgId: string) {
  // The backend swaps the cookie for the new organization's session and ends the old one.
  const s = await post<SessionPayload>("/auth/switch-org", { org_id: orgId }, await accessToken());
  adopt(s);
  window.location.reload();
}

/** The current access token, refreshed when it is about to expire ("" without a session). */
export async function accessToken(): Promise<string> {
  if (useSession.getState().status !== "authenticated") return "";
  if (accessExp - Date.now() < 30_000) await refresh();
  return access;
}

/** fetch with the bearer token; on 401 refreshes once and retries. In demo mode it is a plain fetch. */
export async function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  // A screen may fire requests before its gate decided the mode: wait for it instead of sending no token.
  if (!MOCK && useSession.getState().status === "loading") await bootstrapAuth();
  if (MOCK) return fetch(url, init);
  if (!authEnabled()) {
    const open = await fetch(url, init);
    announcePlanLimit(open);
    return open;
  }
  const withToken = (tok: string): RequestInit => ({ ...init, headers: { ...(init.headers as Record<string, string> | undefined), ...(tok ? { Authorization: `Bearer ${tok}` } : {}) } });
  let res = await fetch(url, withToken(await accessToken()));
  if (res.status === 401 && (await refresh())) res = await fetch(url, withToken(access));
  if (res.status === 401) clear();
  announcePlanLimit(res);
  return res;
}

/** Progress of an upload: bytes sent so far and the total. */
export type UploadProgress = (loaded: number, total: number) => void;

/**
 * authFetch for uploads, with progress: fetch() cannot report how much of a request body was sent, so the
 * body goes through XMLHttpRequest (same token, same refresh-and-retry on 401, same plan-limit notice).
 * Resolves with a Response built from the answer; rejects only on network errors or abort.
 */
export async function authUpload(url: string, init: { method: string; body: XMLHttpRequestBodyInit; headers?: Record<string, string>; signal?: AbortSignal },
  onProgress?: UploadProgress): Promise<Response> {
  if (!MOCK && useSession.getState().status === "loading") await bootstrapAuth();
  const send = (tok: string) => new Promise<Response>((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open(init.method, url);
    for (const [k, v] of Object.entries(init.headers ?? {})) x.setRequestHeader(k, v);
    if (tok) x.setRequestHeader("Authorization", `Bearer ${tok}`);
    if (onProgress) x.upload.onprogress = (e) => onProgress(e.loaded, e.lengthComputable ? e.total : 0);
    x.onload = () => resolve(new Response(x.status === 204 ? null : x.responseText, { status: x.status, statusText: x.statusText,
      headers: { "Content-Type": x.getResponseHeader("Content-Type") ?? "application/json" } }));
    x.onerror = () => reject(new TypeError("network error"));
    x.onabort = () => reject(new DOMException("aborted", "AbortError"));
    init.signal?.addEventListener("abort", () => x.abort(), { once: true });
    x.send(init.body);
  });
  if (MOCK || !authEnabled()) {
    const open = await send("");
    announcePlanLimit(open);
    return open;
  }
  let res = await send(await accessToken());
  if (res.status === 401 && (await refresh())) res = await send(access);
  if (res.status === 401) clear();
  announcePlanLimit(res);
  return res;
}

/** The WebSocket URL with the access token as ?access_token= (how the backend authenticates /ws). */
export async function wsUrl(base: string): Promise<string> {
  if (!authEnabled() || MOCK) return base;
  const tok = await accessToken();
  if (!tok) return base;
  return `${base}${base.includes("?") ? "&" : "?"}access_token=${encodeURIComponent(tok)}`;
}

/** Permission check for gating UI. In demo mode (auth off) everything is allowed, as before. */
export function can(perm: string): boolean {
  const s = useSession.getState();
  return s.status !== "authenticated" || s.permissions.includes(perm);
}

/** React hook version of can(). */
export const useCan = (perm: string) => useSession((s) => s.status !== "authenticated" || s.permissions.includes(perm));

/**
 * A same-origin path to come back to after login, or "/" when the value is missing or unsafe
 * (absolute URLs, protocol-relative "//host", backslashes or the auth pages themselves).
 */
export function safeReturnPath(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\") || /[\u0000-\u001f]/.test(raw)) return "/";
  const path = raw.split(/[?#]/)[0];
  if (["/login", "/register", "/invite", "/forgot", "/reset", "/verify"].includes(path)) return "/";
  return raw;
}

/** The login URL that brings the user back to `returnTo` afterwards. */
export function loginPath(returnTo: string): string {
  const next = safeReturnPath(returnTo);
  return next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
}

/** Display name of an organization of the session (falls back to a short id). */
export function orgLabel(o: OrgRef | undefined, fallbackId = ""): string {
  return o?.name?.trim() || (o?.org_id ?? fallbackId).slice(0, 8);
}
