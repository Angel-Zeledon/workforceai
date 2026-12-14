import { call } from "../api";
import { API_URL, MOCK } from "../config";
import { authFetch } from "../session";
import type { OAuthProbe } from "./mcpOauth";
import type {
  AgentControl, ApiSource, Connection, DatabaseConfig, DbResult, DbSchema, EmailDraft, Grant, McpToolDef, OrgControls, PlanReview, ProviderDef, SpendLimitStatus, UsageRow,
} from "./types";

const items = <T>(x: any): T[] => (Array.isArray(x) ? x : Array.isArray(x?.items) ? x.items : []);

/** Stable error code of a failed call (mock throws the code; the real client throws "METHOD path -> status"). */
export function errCode(e: unknown): string {
  const m = e instanceof Error ? e.message : String(e);
  if (/^[a-z_]+$/.test(m)) return m;
  // the API layer's error keeps the server's stable code ({"code": "credential_required"})
  const code = (e as { code?: unknown } | null)?.code;
  return typeof code === "string" && /^[a-z_]+$/.test(code) ? code : "request_failed";
}

export interface TestResult { status: "ok" | "failed"; latency_ms: number; account_label: string | null; granted_capabilities: string[]; error_code?: string }
/** The server answers {ok, code, status: <connection status>}; the mock answers {status: "ok"|"failed"}. Accept both,
 *  otherwise a healthy live connection (status "active") would be shown as a failed test. */
export function normalizeTest(r: TestResult & { ok?: boolean; code?: string }): TestResult {
  const ok = typeof r.ok === "boolean" ? r.ok : r.status === "ok";
  return { status: ok ? "ok" : "failed", latency_ms: r.latency_ms ?? 0, account_label: r.account_label ?? null,
    granted_capabilities: r.granted_capabilities ?? [], error_code: ok ? undefined : (r.error_code ?? r.code) };
}
export interface CreateConnectionInput {
  provider: string; kind: "oauth2" | "api_key"; label: string; capabilities: string[];
  resource_scope?: Record<string, string[] | number>;
  expires_at?: string | null;
  oauth_client_id?: string;
  /** WRITE-ONLY. Sent once in this call; callers must not keep it anywhere. */
  oauth_client_secret?: string;
  /** WRITE-ONLY. Sent once in this call; callers must not keep it anywhere. */
  secret?: string;
  /** "simulated" stores no secret and answers with sample data; the server defaults to "live". */
  mode?: "live" | "simulated";
  /** custom_api only: the read-only HTTP source. */
  source?: ApiSource;
  /** database only: where the read-only database is (never the password; with connection_string, only description/schemas). */
  database?: Partial<DatabaseConfig>;
  /** database only. WRITE-ONLY: a pasted postgresql:// URL; the server splits it and keeps only the password (in the vault). */
  connection_string?: string;
  /** D3: the department (office) it belongs to; "" = the whole company. */
  office_id?: string;
}

export const connApi = {
  providers: async () => items<ProviderDef>(await call("GET", "/connection-providers")),
  list: async () => items<Connection>(await call("GET", "/connections")),
  create: (b: CreateConnectionInput) => call<Connection>("POST", "/connections", b),
  /** `source` (custom_api) is a full replace. */
  patch: (id: string, b: Partial<Pick<Connection, "label" | "read_only" | "limits" | "source" | "database" | "office_id">> & {
    /** WRITE-ONLY: a new secret with the change; needed (without admin rights) to change where the secret goes. */
    secret?: string;
  }) => call<Connection>("PATCH", `/connections/${id}`, b),
  oauthStart: (id: string) => call<{ auth_url: string; expires_at: string }>("POST", `/connections/${id}/oauth/start`),
  /** Mock only: simulates the provider redirect landing on the callback. */
  oauthSimulateCallback: (id: string, denyScopes = false) => call<Connection>("GET", `/connections/oauth/callback?connection_id=${id}${denyScopes ? "&deny_scopes=1" : ""}`),
  rotate: (id: string, secret: string) => call<Connection>("PUT", `/connections/${id}/credential`, { secret }),
  test: (id: string) => call<TestResult & { ok?: boolean; code?: string }>("POST", `/connections/${id}/test`).then(normalizeTest),
  suspend: (id: string) => call<Connection>("POST", `/connections/${id}/suspend`),
  resume: (id: string) => call<Connection>("POST", `/connections/${id}/resume`),
  revoke: (id: string, confirmName: string) => call<Connection>("POST", `/connections/${id}/revoke`, { confirm_name: confirmName }),
  grants: async (id: string) => items<Grant>(await call("GET", `/connections/${id}/grants`)),
  putGrant: (id: string, agentId: string, b: { capabilities: string[]; resource_scope?: Grant["resource_scope"]; constraints?: Grant["constraints"]; valid_until?: string | null; confirm_name?: string }) =>
    call<Grant>("PUT", `/connections/${id}/grants/${agentId}`, b),
  approveGrant: (id: string, agentId: string) => call<Grant>("POST", `/connections/${id}/grants/${agentId}`, { approve: true }),
  deleteGrant: (id: string, agentId: string) => call<unknown>("DELETE", `/connections/${id}/grants/${agentId}`),
  usage: async (id: string) => items<UsageRow>(await call("GET", `/connections/${id}/usage`)),
  /** Mock only: an agent "tries" a capability; the policy decides and the result is logged. */
  simulateUse: (id: string, agentId: string, capability: string) => call<UsageRow>("POST", `/connections/${id}/usage/simulate`, { agent_id: agentId, capability }),
  agentGrants: async (agentId: string) => items<Grant>(await call("GET", `/agents/${agentId}/connections`)),
};

/** Like call(), but a failed answer throws its stable code ({"code": "sql_not_read_only"}) instead of the generic
 *  "METHOD path -> status" message, so the database screens can say exactly why a query was refused. */
async function callCode<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (MOCK) return call<T>(method, path, body);
  const res = await authFetch(`${API_URL}${path}`, {
    method, cache: "no-store",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let data: any = {};
  try { data = text ? JSON.parse(text) : {}; } catch { /* not JSON */ }
  if (!res.ok) throw new Error(typeof data?.code === "string" && /^[a-z_]+$/.test(data.code) ? data.code : "request_failed");
  return data as T;
}

/** Read-only database sources: what the database user may read, and one test query by hand (the agents' rules). */
export const dbApi = {
  /** POST /connections for provider "database", keeping the server's code (e.g. a malformed connection string). */
  create: (b: CreateConnectionInput) => callCode<Connection>("POST", "/connections", b),
  /** `schema` narrows the listing to one schema (a BigQuery dataset); the server answers the same for databases and warehouses. */
  schema: (id: string, f?: { schema?: string; table?: string }) => {
    const q = new URLSearchParams();
    if (f?.schema) q.set("schema", f.schema);
    if (f?.table) q.set("table", f.table);
    return callCode<DbSchema>("GET", `/connections/${id}/database/schema${q.size ? `?${q}` : ""}`);
  },
  query: (id: string, sql: string) => callCode<DbResult>("POST", `/connections/${id}/database/query`, { sql }),
};

/** MCP servers: list a server's tools. The key (write-only) travels once in the body and is not kept anywhere. */
export const mcpApi = {
  discover: async (source: ApiSource, key: string, officeId?: string) =>
    (await callCode<{ tools: McpToolDef[] }>("POST", "/connections/mcp/discover", { source, key, office_id: officeId || undefined })).tools ?? [],
  /** Does the server want a company login (OAuth)? Lists who would log the admin in and the scopes. Nothing is stored. */
  detect: (baseUrl: string, officeId?: string) =>
    callCode<OAuthProbe>("POST", "/connections/mcp/oauth/detect", { base_url: baseUrl, office_id: officeId || undefined }),
  /** The tools of an existing connection's server (it uses the stored key or login). */
  tools: async (id: string) => {
    const r = await callCode<{ tools?: McpToolDef[]; missing?: string[] }>("POST", `/connections/${id}/mcp/tools`);
    return { tools: r.tools ?? [], missing: r.missing ?? [] };
  },
  /** Confirms the list: the server discovers again and keeps exactly these read-only names. */
  save: (id: string, readOnly: string[]) => callCode<Connection>("PUT", `/connections/${id}/mcp/tools`, { read_only: readOnly }),
};

export interface OperatingHoursInterval { day: number; open: string; close: string }
export interface OperatingHours { enabled: boolean; timezone: string; weekly: OperatingHoursInterval[]; open_now?: boolean; next_open_at?: string | null }
export interface AnomalySettings { disabled: boolean; auto_freeze: boolean; rules?: string[] }

export const hoursApi = {
  get: () => call<OperatingHours>("GET", "/org/operating-hours"),
  put: (b: Pick<OperatingHours, "enabled" | "timezone" | "weekly">) => call<OperatingHours>("PUT", "/org/operating-hours", b),
  anomaly: () => call<AnomalySettings>("GET", "/org/anomaly-settings"),
  putAnomaly: (b: Pick<AnomalySettings, "disabled" | "auto_freeze">) => call<AnomalySettings>("PUT", "/org/anomaly-settings", b),
};

export const ctlApi = {
  controls: () => call<OrgControls>("GET", "/org/controls"),
  setReadOnly: (on: boolean) => call<OrgControls>("PUT", "/org/controls", { mode: on ? "read_only" : "normal" }),
  setSettings: (settings: Partial<OrgControls["settings"]>) => call<OrgControls>("PUT", "/org/controls", { settings }),
  killSwitch: (level: "freeze" | "lockdown", reason: string) => call<OrgControls>("POST", "/org/controls/kill-switch", { level, reason }),
  setToolDisabled: (tool: string, disabled: boolean) => call<OrgControls>("POST", "/org/controls/tools", { tool, disabled }),
  release: (reason: string, resume: "all" | "none") => call<OrgControls>("POST", "/org/controls/release", { reason, resume_connections: resume }),
  agentControls: async () => items<AgentControl>(await call("GET", "/agent-controls")),
  agentControl: (id: string, action: "pause" | "resume", reason?: string) => call<AgentControl>("POST", `/agents/${id}/control`, { action, drain: "graceful", reason }),
  spend: async () => items<SpendLimitStatus>(await call("GET", "/spend-limits/status")),
  outbox: async () => items<EmailDraft>(await call("GET", "/outbox")),
  editDraft: (id: string, b: Partial<Pick<EmailDraft, "to" | "subject" | "body">>) => call<EmailDraft>("PATCH", `/outbox/${id}`, b),
  approveDraft: (id: string, version: number) => call<EmailDraft>("POST", `/outbox/${id}/approve`, { version }),
  rejectDraft: (id: string) => call<EmailDraft>("POST", `/outbox/${id}/reject`),
  cancelHold: (id: string) => call<EmailDraft>("POST", `/tool-calls/${id}/cancel-hold`),
  plans: async () => items<PlanReview>(await call("GET", "/plan-reviews")),
  patchPlan: (id: string, b: { remove_task_ids?: string[]; note?: string; no_external_actions?: boolean }) => call<PlanReview>("PATCH", `/requests/${id}/plan`, b),
  approvePlan: (id: string) => call<PlanReview>("POST", `/requests/${id}/plan/approve`),
  rejectPlan: (id: string) => call<PlanReview>("POST", `/requests/${id}/plan/reject`),
  /** Mock only. */
  simulatePlan: (text?: string) => call<PlanReview>("POST", "/plan-reviews/simulate", { text }),
  devViewer: (id: string) => call<OrgControls>("POST", "/dev/viewer", { id }),
  devAdmins: (count: 1 | 2) => call<OrgControls>("POST", "/dev/admins", { count }),
};
