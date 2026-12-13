// Types for Connections + Controls. They mirror docs/architecture/integrations-credentials.md (sections 3, 12, 14).
// NOTHING here ever carries a secret: only metadata and state.

export type Risk = "low" | "medium" | "high";
export type Reversibility = "full" | "compensating" | "none";
export type ConnStatus = "pending" | "active" | "needs_reauth" | "error" | "suspended" | "revoked" | "expired";
export type ConnKind = "oauth2" | "api_key";
export type AuthMethod = "oauth2_byo_app" | "api_key";
export type Role = "owner" | "admin" | "member";

export type RiskClass = "READ" | "DRAFT" | "WRITE" | "DESTRUCTIVE";
export interface CapabilityDef {
  id: string;
  risk: Risk;
  side_effects: boolean;
  reversibility?: Reversibility;
  default: boolean;
  always_approval?: boolean;
  /** What the action is for the person who approves it: READ | DRAFT | WRITE | DESTRUCTIVE (decided by the server). */
  risk_class?: RiskClass;
  hold_seconds_default?: number;
  /** Gmail: capabilities belong to the read or to the write connection profile (owner decision: separate). */
  profile?: "read" | "write";
  /** agent tools this capability unlocks (e.g. custom_api api.read -> ["api.get"]). */
  tools?: string[];
}
export interface ResourceFilterDef { key: string; type: "list" | "number"; default?: string | number }
export interface ProviderDef {
  id: string;
  auth: AuthMethod[];
  capabilities: CapabilityDef[];
  resource_filters: ResourceFilterDef[];
  available: boolean;
  phase: string;
  /** Gmail splits read and write into two connections. */
  split_read_write?: boolean;
  /** false when the server cannot create live connections (no vault / no OAuth app): only simulated mode works. */
  live_available?: boolean;
}

/** How the API key of a custom_api source travels: Authorization: Bearer, a named header, or a named query parameter. */
export type ApiAuthStyle = "bearer" | "header" | "query" | "oauth";
export interface ApiSourceAuth {
  style: ApiAuthStyle;
  /** header or query parameter name; required for header/query, ignored for bearer. */
  name?: string;
}
export interface ApiEndpoint {
  /** ^[a-z][a-z0-9_]{0,39}$, unique within the source. */
  name: string;
  /** starts with "/", may contain {param} placeholders. */
  path: string;
  /** <= 300 chars, shown to agents. */
  description?: string;
  /** accepted parameter names (path placeholders + query params). */
  params?: string[];
}
/** custom_api: a generic read-only HTTP source. Never carries the secret. */
export interface ApiSource {
  base_url: string;
  auth: ApiSourceAuth;
  /** <= 500 chars: what lives there (shown to agents). */
  description?: string;
  /** <= 30; empty = agents may GET any path under base_url. */
  endpoints?: ApiEndpoint[];
  /** mcp only: the tools discovered on the server, each marked read-only (or not) by the admin. */
  tools?: McpToolDef[];
  /** mcp only: the server takes no key (nothing is stored). */
  no_key?: boolean;
  /** mcp only: the id of the company connector (a program inside its network) that carries the calls; base_url is then an internal address. */
  connector_id?: string;
  /** mcp only: the ERP profile (see GET /erp-profiles). The server reads the tools against it: writes always ask a person, accounting, payments and suppliers are marked sensitive. */
  profile?: string;
  /** mcp only, auth style "oauth": the company login. The server fills the addresses by discovering them; the browser only says the scopes. */
  oauth?: McpOAuthInfo;
}
/** The login of an MCP server (no secret: tokens live in the server's vault). */
export interface McpOAuthInfo {
  /** Host-bearing address of the authorization server and of the resource (read-only on screen). */
  issuer?: string;
  authorization_endpoint?: string;
  token_endpoint?: string;
  revocation_endpoint?: string;
  resource?: string;
  registered?: "dynamic" | "manual";
  /** What the admin accepted to ask for; shown before the login. */
  scopes?: string[];
}
/** A tool of an MCP server. `description` is the server's own text: shown to the admin only. */
export interface McpToolDef {
  name: string;
  description?: string;
  params?: string[];
  /** The admin's decision: only read-only tools run without approval (mcp.read); every other call (mcp.act) waits for a person. */
  read_only?: boolean;
  /** Server fingerprint of the tool as the admin approved it; echoed back untouched (the server decides what it means). */
  hash?: string;
  /** The server changed or dropped this tool since the admin approved it: it stays refused until confirmed again. */
  changed?: boolean;
  /** Re-discovery only: the server lists it now and the saved list did not. */
  new?: boolean;
}

export interface CredentialMeta {
  kind: "oauth_refresh" | "api_key";
  /** last 4 characters, only for secrets of >= 20 chars; never the secret. */
  hint: string | null;
  version: number;
  expires_at: string | null;
  rotated_at: string | null;
  created_at: string;
}
export interface ConnLimits {
  per_day?: number;
  write_per_day?: number;
  max_items_per_call?: number;
  monthly_budget_usd?: number;
}
export interface Connection {
  id: string;
  provider: string;
  kind: ConnKind;
  label: string;
  account_label: string | null;
  mode: "live" | "simulated";
  status: ConnStatus;
  status_reason: string | null;
  /** Vendor-specific integration switched off for v1 (VENDOR_INTEGRATIONS): kept, but cannot be used. */
  provider_disabled?: boolean;
  profile?: "read" | "write";
  requested_capabilities: string[];
  granted_capabilities: string[];
  resource_scope: Record<string, string[] | number>;
  credential: CredentialMeta | null;
  /** public OAuth client id of the owner's own app ("bring your own app"); the client secret is write-only. */
  oauth_client_id?: string;
  limits: ConnLimits;
  read_only: boolean;
  grants_count: number;
  last_tested_at: string | null;
  last_used_at: string | null;
  created_at: string;
  revoked_at?: string | null;
  pending_provider_revocation?: boolean;
  /** custom_api only: the read-only HTTP source (base URL, how the key is sent, endpoints). */
  source?: ApiSource;
  /** database only: where the read-only database is and as whom we log in. Never the password. */
  database?: DatabaseConfig;
  /** D3: the department (office) the connection belongs to; "" or missing = the whole company. */
  office_id?: string;
  /** D3: the person may manage it (an admin, or the responsible of its department). */
  can_manage?: boolean;
}

/** "database" provider: a read-only database source. The password is write-only and never comes back. */
export type DbEngine = "postgres" | "mysql";
export type DbSslMode = "disable" | "require" | "verify-ca" | "verify-full";
export interface DatabaseConfig {
  engine: DbEngine;
  host: string;
  port: number;
  database: string;
  user: string;
  sslmode: DbSslMode;
  /** <= 500 chars: what lives there (shown to agents). */
  description?: string;
  /** schemas the agents may see; empty = every schema the database user may read. */
  schemas?: string[];
}
export interface DbColumn { name: string; type: string; not_null: boolean; comment?: string }
export interface DbTable { schema: string; name: string; kind: string; comment?: string; rows_estimate: number; columns: DbColumn[] }
export interface DbSchema { tables: DbTable[]; truncated: boolean }
export interface DbResult {
  columns: { name: string; type: string }[];
  /** server text form of each value; null is SQL NULL. */
  rows: (string | null)[][];
  row_count: number;
  truncated: boolean;
  truncated_by?: "rows" | "bytes";
  elapsed_ms: number;
  error?: { sqlstate: string; message: string };
}

export type GrantStatus = "active" | "pending_second_approval" | "revoked";
export interface Grant {
  id: string;
  connection_id: string;
  agent_id: string;
  capabilities: string[];
  resource_scope: Record<string, string[] | number>;
  constraints: { allowed_recipient_domains?: string[] };
  max_risk: Risk;
  valid_until: string | null;
  status: GrantStatus;
  granted_by: string;
  requested_by: string;
  approved_by: string | null;
  created_at: string;
}

export type Decision = "allowed" | "needs_approval" | "denied";
export interface UsageRow {
  id: string;
  connection_id: string;
  agent_id: string | null;
  tool: string;
  capability: string;
  decision: Decision;
  deny_reason: string | null;
  status: "succeeded" | "failed" | "skipped" | "held";
  resource_ref: string | null;
  items_count: number | null;
  cost_usd: number;
  tainted: boolean;
  created_at: string;
}

export interface Human { id: string; name: string; role: Role }
export interface OrgControls {
  mode: "normal" | "read_only";
  kill_switch_level: "none" | "freeze" | "lockdown";
  reason: string | null;
  set_by: string | null;
  /** name of set_by, resolved by the server */
  set_by_name?: string;
  set_at: string | null;
  settings: { plan_review: "never" | "touches_writes" | "always" };
  /** per-tool kill switch: tools (capability ids) switched off for everybody. */
  disabled_tools: string[];
  humans: Human[];
  viewer: Human;
  /** admins (admin + owner) count: write grants need a second human only when > 1. */
  admin_count: number;
}
export interface AgentControl {
  agent_id: string;
  control: "active" | "paused";
  reason: string | null;
  paused_by: string | null;
  paused_at: string | null;
  read_only: boolean;
}

export interface SpendLimitStatus {
  id: string;
  scope_type: "org" | "agent" | "project" | "connection" | "tool";
  scope_id: string | null;
  period: "day" | "month" | "total";
  limit_usd: number;
  used_usd: number;
  on_hit: "warn" | "pause_and_ask" | "block";
}

export type DraftStatus = "draft" | "pending_approval" | "held" | "sent" | "cancelled" | "rejected" | "blocked";
export interface EmailDraft {
  id: string;
  agent_id: string;
  connection_id: string;
  account_label: string | null;
  to: string[];
  subject: string;
  body: string;
  status: DraftStatus;
  block_reason: string | null;
  /** at least one recipient only appears in external (untrusted) content. */
  origin_external: boolean;
  new_recipient: boolean;
  /** what the agent wrote, present once a person has edited the draft (the server keeps it in memory only). */
  original?: { to: string[]; subject: string; body: string };
  reversibility: Reversibility;
  /** server-decided: mandatory cancellation window, in seconds (>= 60). */
  hold_seconds: number;
  hold_until: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PlanTaskReview {
  id: string; title: string; agent_id: string; depends_on: string[];
}
export interface ReachableConnection {
  connection_id: string; label: string; agent_id: string; capabilities: string[];
}
export interface PlanReview {
  id: string;
  request_text: string;
  status: "plan_ready" | "approved" | "rejected";
  tasks: PlanTaskReview[];
  reachable_connections: ReachableConnection[];
  approvals_expected: { min: number; reason_keys: string[] };
  est_cost_usd: { p50: number; p90: number };
  est_duration_s: { p50: number };
  /** true when some reachable connection has write capabilities: review is mandatory (owner decision). */
  review_required: boolean;
  no_external_actions: boolean;
  note: string;
}

export interface CanDoEntry {
  agent_id: string;
  grants: Grant[];
}
