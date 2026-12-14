/** Pure helpers of the cloud data warehouse forms (Snowflake, BigQuery, Databricks SQL; read only): guided fields ->
 *  the JSON secret the server expects (backend/internal/connections/warehouse), and the same checks as the server.
 *  No React, no network. The secrets (token, private key, service account file) are NEVER part of the draft: they stay
 *  in uncontrolled inputs of the wizard / drawer and reach `buildWarehouseSecret` only at the moment of sending. */

export const WH_PROVIDERS = ["snowflake", "bigquery", "databricks"] as const;
export type WhKind = (typeof WH_PROVIDERS)[number];
export const isWarehouse = (id: string | undefined): id is WhKind => !!id && (WH_PROVIDERS as readonly string[]).includes(id);

/** snowflake: keypair | oauth. bigquery: service_account | token. databricks: token. */
export type WhAuth = "keypair" | "oauth" | "service_account" | "token";
export const WH_AUTHS: Record<WhKind, WhAuth[]> = { snowflake: ["keypair", "oauth"], bigquery: ["service_account", "token"], databricks: ["token"] };

export interface WhDraft {
  kind: WhKind;
  auth: WhAuth;
  /** Snowflake */
  account: string;
  user: string;
  role: string;
  warehouse: string;
  database: string;
  /** Snowflake and Databricks */
  schema: string;
  /** BigQuery */
  project: string;
  dataset: string;
  location: string;
  /** Databricks */
  host: string;
  httpPath: string;
  catalog: string;
}

export type WhErrCode =
  | "account_required" | "account_invalid" | "account_url"
  | "user_required" | "name_invalid"
  | "project_required" | "project_invalid" | "dataset_invalid" | "location_invalid"
  | "host_required" | "host_invalid" | "host_not_databricks" | "http_path_required" | "http_path_invalid";
export type WhErrField = "account" | "user" | "role" | "warehouse" | "database" | "schema" | "project" | "dataset" | "location" | "host" | "httpPath" | "catalog";
export type WhErrors = Partial<Record<WhErrField, WhErrCode>>;

/** What the person types in the secret inputs, read from the DOM at send time (never kept). */
export interface WhCreds {
  /** OAuth token of a person (Snowflake, BigQuery) or the Databricks token */
  token?: string;
  /** Snowflake: private key in PEM */
  privateKey?: string;
  /** BigQuery: the text of the service account JSON file */
  serviceAccountText?: string;
}
export type WhCredErrCode = "token_required" | "key_required" | "key_invalid" | "key_encrypted" | "file_required" | "file_not_json" | "file_not_service_account";

export const emptyWhDraft = (kind: WhKind): WhDraft => ({
  kind, auth: WH_AUTHS[kind][0], account: "", user: "", role: "", warehouse: "", database: "", schema: "",
  project: "", dataset: "", location: "", host: "", httpPath: "", catalog: "",
});

const SF_ACCOUNT_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$/;
const NAME_RE = /^[^\x00-\x1f\x7f]{0,255}$/;
const BQ_PROJECT_RE = /^[a-z][a-z0-9.:-]{4,100}$/;
const BQ_LOCATION_RE = /^[A-Za-z0-9-]{2,40}$/;
const IDENT_RE = /^[A-Za-z0-9_$-]{1,128}$/;
const DBX_HOST_RE = /^[a-z0-9][a-z0-9.-]{0,200}$/;
const DBX_DOMAINS = [".databricks.com", ".azuredatabricks.net", ".databricks.azure.cn", ".databricks.azure.us"];
/** /sql/1.0/warehouses/<id> (or the older /sql/1.0/endpoints/<id>), as the "Connection details" tab of a SQL warehouse shows it */
const HTTP_PATH_RE = /^\/?sql\/1\.0\/(?:warehouses|endpoints)\/([A-Za-z0-9]{4,64})\/?$/;

/** "https://adb-1.azuredatabricks.net/" -> "adb-1.azuredatabricks.net" (what the server also does). */
export const normalizeHost = (h: string) => h.trim().replace(/^https?:\/\//i, "").replace(/\/+$/, "").toLowerCase();
/** The id of the SQL warehouse inside its HTTP path, or "" when the path is not one. */
export const warehouseIdOf = (httpPath: string) => HTTP_PATH_RE.exec(httpPath.trim())?.[1] ?? "";

/** Field errors of the non-secret fields (the credential has its own check, `validateWhCreds`). */
export function validateWh(d: WhDraft): WhErrors {
  const e: WhErrors = {};
  const badName = (v: string) => !NAME_RE.test(v.trim());
  if (d.kind === "snowflake") {
    const a = d.account.trim();
    if (!a) e.account = "account_required";
    else if (/^https?:\/\//i.test(a) || /snowflakecomputing\.com/i.test(a) || a.includes("/")) e.account = "account_url";
    else if (!SF_ACCOUNT_RE.test(a)) e.account = "account_invalid";
    if (d.auth === "keypair" && !d.user.trim()) e.user = "user_required";
    else if (d.auth === "keypair" && badName(d.user)) e.user = "name_invalid";
    if (badName(d.role)) e.role = "name_invalid";
    if (badName(d.warehouse)) e.warehouse = "name_invalid";
    if (badName(d.database)) e.database = "name_invalid";
    if (badName(d.schema)) e.schema = "name_invalid";
  } else if (d.kind === "bigquery") {
    const p = d.project.trim();
    if (!p) e.project = "project_required"; else if (!BQ_PROJECT_RE.test(p)) e.project = "project_invalid";
    if (d.dataset.trim() && !IDENT_RE.test(d.dataset.trim())) e.dataset = "dataset_invalid";
    if (d.location.trim() && !BQ_LOCATION_RE.test(d.location.trim())) e.location = "location_invalid";
  } else {
    const h = normalizeHost(d.host);
    if (!h) e.host = "host_required";
    else if (!DBX_HOST_RE.test(h)) e.host = "host_invalid";
    else if (!DBX_DOMAINS.some((s) => h.endsWith(s))) e.host = "host_not_databricks";
    const p = d.httpPath.trim();
    if (!p) e.httpPath = "http_path_required"; else if (!warehouseIdOf(p)) e.httpPath = "http_path_invalid";
    if (badName(d.catalog)) e.catalog = "name_invalid";
    if (badName(d.schema)) e.schema = "name_invalid";
  }
  return e;
}
export const hasWhErrors = (e: WhErrors) => Object.values(e).some(Boolean);

/** What a service account file (the JSON Google gives) must have; only these two fields are kept. */
export function parseServiceAccount(text: string): { ok: true; clientEmail: string; privateKey: string; projectId: string } | { ok: false; code: WhCredErrCode } {
  let j: unknown;
  try { j = JSON.parse(text); } catch { return { ok: false, code: "file_not_json" }; }
  const o = (j && typeof j === "object" ? j : {}) as Record<string, unknown>;
  const email = typeof o.client_email === "string" ? o.client_email.trim() : "";
  const key = typeof o.private_key === "string" ? o.private_key : "";
  if (!email || !/-----BEGIN [A-Z ]*PRIVATE KEY-----/.test(key)) return { ok: false, code: "file_not_service_account" };
  return { ok: true, clientEmail: email, privateKey: key, projectId: typeof o.project_id === "string" ? o.project_id.trim() : "" };
}

/** The first problem of the credential the person typed, or null. */
export function validateWhCreds(d: WhDraft, c: WhCreds): WhCredErrCode | null {
  if (d.auth === "keypair") {
    const k = (c.privateKey ?? "").trim();
    if (!k) return "key_required";
    if (/-----BEGIN ENCRYPTED PRIVATE KEY-----/.test(k)) return "key_encrypted";
    if (!/-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+-----END [A-Z ]*PRIVATE KEY-----/.test(k)) return "key_invalid";
    return null;
  }
  if (d.auth === "service_account") {
    const t = (c.serviceAccountText ?? "").trim();
    if (!t) return "file_required";
    const p = parseServiceAccount(t);
    return p.ok ? null : p.code;
  }
  return (c.token ?? "").trim() ? null : "token_required";
}

const put = (o: Record<string, unknown>, k: string, v: string) => { const s = v.trim(); if (s) o[k] = s; };

/** The JSON secret of the server (docs/architecture/data-warehouse-sources.md, «Credenciales»). Assumes the draft and
 *  the credential passed their checks. Optional fields that are empty are left out. */
export function buildWarehouseSecret(d: WhDraft, c: WhCreds): string {
  const o: Record<string, unknown> = {};
  if (d.kind === "snowflake") {
    put(o, "account", d.account);
    if (d.auth === "keypair") { o.token_type = "keypair"; put(o, "user", d.user); o.private_key = (c.privateKey ?? "").trim() + "\n"; }
    else { o.token_type = "oauth"; o.token = (c.token ?? "").trim(); }
    put(o, "role", d.role); put(o, "warehouse", d.warehouse); put(o, "database", d.database); put(o, "schema", d.schema);
  } else if (d.kind === "bigquery") {
    put(o, "project_id", d.project); put(o, "location", d.location); put(o, "dataset", d.dataset);
    if (d.auth === "service_account") {
      const sa = parseServiceAccount(c.serviceAccountText ?? "");
      if (sa.ok) o.service_account = { client_email: sa.clientEmail, private_key: sa.privateKey };
    } else o.access_token = (c.token ?? "").trim();
  } else {
    o.host = normalizeHost(d.host);
    o.warehouse_id = warehouseIdOf(d.httpPath);
    o.token = (c.token ?? "").trim();
    put(o, "catalog", d.catalog); put(o, "schema", d.schema);
  }
  return JSON.stringify(o);
}

/** Codes the server may answer for a warehouse call; each has a conn.wh.err.<code> text or falls back to conn.db.err. */
export const WH_OWN_ERROR_CODES = ["wh_not_configured", "wh_unreachable", "wh_query_failed", "reauth_required", "sql_timeout", "invalid_args"] as const;
export const isWhOwnError = (c: string | undefined): boolean => !!c && (WH_OWN_ERROR_CODES as readonly string[]).includes(c);
