// AI Workforce OS SDK for TypeScript. Thin on purpose: one class, no dependencies (global fetch and node:crypto),
// types for the answers, and the helpers an integration always needs (OAuth with PKCE, webhook signature check).
import { createHmac, createHash, randomBytes, timingSafeEqual } from "node:crypto";

export type Scope =
  | "requests:read" | "requests:write" | "chat:write" | "deliverables:read" | "files:read" | "files:write"
  | "approvals:decide" | "traces:read" | "agents:read" | "usage:read";

export interface ChatAnswer {
  status: "answered" | "accepted" | "refused";
  agent?: string;
  answer?: string;
  sources: string[];
  request_id?: string;
  code?: string;
  notes?: string[];
}
export interface Agent { id: string; name: string; role?: string }
export interface Request { id: string; text?: string; status?: string }
export interface Deliverable { id: string; request_id?: string; title?: string }
export interface Approval { id: string; title?: string; risk?: string; status?: string }
export interface List<T> { items: T[] }
export interface TokenSet { access_token: string; refresh_token?: string; token_type: string; expires_in: number; scope: string }

/** The server answered with an error. `message` is safe to show; `code` is stable. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfter?: number;
  constructor(status: number, code: string, message: string, retryAfter?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

export interface ClientOptions {
  /** e.g. https://workforce.acme.com (without /api/public/v1) */
  baseUrl: string;
  /** App key (aiwk_live_..., aiwk_test_... for the sandbox) or an OAuth access token (aiwu_...). */
  token: string;
  /** Service keys that act for a person: that person's e-mail (header X-On-Behalf-Of). */
  onBehalfOf?: string;
  fetch?: typeof fetch;
  /** Retries on 429/5xx for idempotent calls (default 2). */
  retries?: number;
}

export class Client {
  private readonly base: string;
  private readonly o: ClientOptions;
  constructor(o: ClientOptions) {
    this.o = o;
    this.base = o.baseUrl.replace(/\/+$/, "") + "/api/public/v1";
  }

  private async call<T>(method: string, path: string, body?: unknown, extra: Record<string, string> = {}): Promise<T> {
    const f = this.o.fetch ?? fetch;
    const headers: Record<string, string> = { Authorization: `Bearer ${this.o.token}`, Accept: "application/json", ...extra };
    if (this.o.onBehalfOf) headers["X-On-Behalf-Of"] = this.o.onBehalfOf;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const attempts = 1 + (method === "GET" ? (this.o.retries ?? 2) : 0);
    for (let i = 0; ; i++) {
      const res = await f(this.base + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
      const text = await res.text();
      let data: unknown = undefined;
      try { data = text ? JSON.parse(text) : undefined; } catch { data = undefined; }
      if (res.ok) return data as T;
      const retry = Number(res.headers.get("Retry-After") ?? "0");
      if ((res.status === 429 || res.status >= 500) && i + 1 < attempts) {
        await new Promise((r) => setTimeout(r, Math.min(retry > 0 ? retry * 1000 : 200 * 2 ** i, 5000)));
        continue;
      }
      const e = (data ?? {}) as { code?: string; error?: string; message?: string };
      throw new ApiError(res.status, e.code ?? e.error ?? "error", e.message ?? e.error ?? `HTTP ${res.status}`, retry || undefined);
    }
  }

  agents() { return this.call<List<Agent>>("GET", "/agents"); }
  requests() { return this.call<List<Request>>("GET", "/requests"); }
  request(id: string) { return this.call<Request>("GET", `/requests/${encodeURIComponent(id)}`); }
  submit(text: string, opts: { budgetCapUsd?: number } = {}) {
    return this.call<{ request_id: string }>("POST", "/requests", { text, budget_cap_usd: opts.budgetCapUsd });
  }
  /** Ask the assistant as a person (the same router as the employee chat). */
  chat(text: string, opts: { officeId?: string; waitSeconds?: number; idempotencyKey?: string } = {}) {
    return this.call<ChatAnswer>("POST", "/chat", { text, office_id: opts.officeId, wait_seconds: opts.waitSeconds },
      opts.idempotencyKey ? { "Idempotency-Key": opts.idempotencyKey } : {});
  }
  trace(requestId: string) { return this.call<unknown>("GET", `/requests/${encodeURIComponent(requestId)}/trace`); }
  deliverables() { return this.call<List<Deliverable>>("GET", "/deliverables"); }
  deliverable(id: string) { return this.call<Deliverable>("GET", `/deliverables/${encodeURIComponent(id)}`); }
  approvals() { return this.call<List<Approval>>("GET", "/approvals"); }
  decide(approvalId: string, decision: "approve" | "reject", opts: { email: string; note?: string }) {
    return this.call<Approval>("POST", `/approvals/${encodeURIComponent(approvalId)}/decision`, { decision, email: opts.email, note: opts.note });
  }
  usage() { return this.call<unknown>("GET", "/usage"); }
}

// ---- OAuth 2.0 authorization code + PKCE (the person signs in on the platform, the app never sees a password) ----

const b64url = (b: Buffer) => b.toString("base64url");

export function newPkce(): { verifier: string; challenge: string } {
  const verifier = b64url(randomBytes(48));
  return { verifier, challenge: b64url(createHash("sha256").update(verifier).digest()) };
}

export function authorizeUrl(o: { baseUrl: string; clientId: string; redirectUri: string; scopes: Scope[]; state: string; challenge: string }): string {
  const q = new URLSearchParams({ client_id: o.clientId, redirect_uri: o.redirectUri, scope: o.scopes.join(" "), state: o.state,
    code_challenge: o.challenge, code_challenge_method: "S256" });
  return `${o.baseUrl.replace(/\/+$/, "")}/oauth/consent?${q}`;
}

async function tokenCall(baseUrl: string, form: Record<string, string>, f: typeof fetch = fetch): Promise<TokenSet> {
  const res = await f(`${baseUrl.replace(/\/+$/, "")}/api/public/oauth/token`, { method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: new URLSearchParams(form).toString() });
  const data = (await res.json().catch(() => ({}))) as TokenSet & { error?: string };
  if (!res.ok) throw new ApiError(res.status, data.error ?? "error", "La autorización no es válida. Vuelve a iniciar el proceso.");
  return data;
}
export const exchangeCode = (o: { baseUrl: string; clientId: string; code: string; verifier: string; redirectUri: string; fetch?: typeof fetch }) =>
  tokenCall(o.baseUrl, { grant_type: "authorization_code", code: o.code, code_verifier: o.verifier, redirect_uri: o.redirectUri, client_id: o.clientId }, o.fetch);
export const refreshToken = (o: { baseUrl: string; clientId: string; refreshToken: string; fetch?: typeof fetch }) =>
  tokenCall(o.baseUrl, { grant_type: "refresh_token", refresh_token: o.refreshToken, client_id: o.clientId }, o.fetch);

// ---- webhooks ----

/**
 * Verifies a webhook delivery. `rawBody` must be the bytes received, before any JSON parsing. Rejects a bad signature
 * and a timestamp older (or newer) than `toleranceSeconds` (replay). Remember `X-AIWOS-Delivery` to drop duplicates.
 */
export function verifyWebhook(secret: string, header: string, rawBody: string | Buffer, opts: { toleranceSeconds?: number; now?: number } = {}): boolean {
  let t = "";
  const sigs: string[] = [];
  for (const part of header.split(",")) {
    const [k, v] = part.trim().split("=");
    if (k === "t") t = v ?? "";
    if (k === "v1" && v) sigs.push(v);
  }
  const ts = Number(t);
  if (!Number.isInteger(ts) || sigs.length === 0) return false;
  const now = opts.now ?? Math.floor(Date.now() / 1000);
  if (Math.abs(now - ts) > (opts.toleranceSeconds ?? 300)) return false;
  const want = createHmac("sha256", secret).update(`${t}.`).update(rawBody).digest();
  return sigs.some((s) => {
    const got = Buffer.from(s, "hex");
    return got.length === want.length && timingSafeEqual(got, want);
  });
}
