/**
 * Data inboxes (docs/architecture/data-inboxes.md): pure helpers of the admin UI. A data inbox is a URL + secret
 * token any software (a script, an ERP export, n8n / Zapier / Make, curl) can POST JSON, CSV or files to.
 * Contract: backend/internal/api/inboxes.go (/api/v1/data-inboxes and the public POST /api/v1/inbox/{id}).
 */

export type InboxMode = "data" | "email";
export type EmailProvider = "auto" | "postmark" | "mailgun" | "sendgrid";
export const EMAIL_PROVIDERS: EmailProvider[] = ["auto", "postmark", "mailgun", "sendgrid"];
export interface InboxEmail { provider: EmailProvider; sender_allow: string[]; has_signing_key: boolean }
/** signing_key: undefined keeps the stored one, "" removes it (Mailgun only) */
export interface InboxEmailInput { provider: EmailProvider; sender_allow: string[]; signing_key?: string }
export const MAX_SENDER_ALLOW = 100;

export type InboxKind = "json" | "csv" | "files";
export const INBOX_KINDS: InboxKind[] = ["json", "csv", "files"];

/** What the team does with each arrival (off by default). The work runs as a request that needs a person's approval for anything external. */
export interface InboxTrigger {
  enabled: boolean; instruction: string;
  /** office the work is asked from ("" = the general office) */
  office_id: string;
  /** optional agent the work goes to ("" = the assistant plans it) */
  agent_id: string;
  max_per_hour: number;
  /** person the work runs on behalf of (who saved the trigger) */
  requested_by?: string;
}
export type InboxTriggerInput = Omit<InboxTrigger, "requested_by">;
export const MAX_INSTRUCTION = 2000;
export const MAX_TRIGGER_PER_HOUR = 20;
export const DEFAULT_TRIGGER_PER_HOUR = 20;

export interface DataInbox {
  id: string; name: string; slug: string;
  /** Without a customer: absolute drive folder. With one: relative to the customer's folder. */
  folder: string; customer_id: string;
  allowed: InboxKind[]; max_bytes: number; rate_per_min: number;
  /** last 4 characters of the token, to tell tokens apart (never enough to use it) */
  token_hint: string;
  created_by: string; created_at: string; updated_at: string;
  rotated_at: string | null; revoked_at: string | null; revoked_by?: string;
  last_push_at: string | null; push_count: number;
  status: "active" | "revoked";
  /** absolute destination ("" when the customer's folder cannot be resolved) */
  folder_path: string;
  /** "/api/v1/inbox/<id>" */
  push_path: string;
  /** absolute URL when the server knows its public origin, "" otherwise */
  push_url: string;
  trigger?: InboxTrigger;
  /** "data" (default) or "email": an inbound-email webhook for a mail provider (fixed at creation) */
  mode?: InboxMode;
  email?: InboxEmail;
  /** "/api/v1/inbox/<id>/email" ("" unless mode is email) */
  email_path?: string;
  /** absolute webhook URL when the server knows its public origin */
  email_url?: string;
}
/** Returned at creation and rotation: `token` is the only copy of the secret. */
export interface CreatedDataInbox extends DataInbox { token: string }
export interface DataInboxInput { mode?: InboxMode; email?: InboxEmailInput; name: string; folder?: string; customer_id?: string; allowed: InboxKind[]; max_bytes: number; rate_per_min?: number; trigger?: InboxTriggerInput }
export interface PushedFile { file_id: string; path: string; name: string; version: number; size: number; mime: string; kind: InboxKind; created: boolean; unchanged: boolean }
export interface InboxPush { id: string; inbox_id: string; status: string; size: number; files: PushedFile[]; received_at: string }

export const MIN_MAX_BYTES = 1024;
export const DEFAULT_MAX_MB = 5;
export const MAX_NAME = 80;

/**
 * The absolute push URL: the server's when it has one, otherwise the push path on the API origin the browser
 * uses (apiUrl is API_URL: "/api/v1" behind the same domain, or an absolute URL in development).
 */
export function pushUrlOf(ib: Pick<DataInbox, "push_url" | "push_path">, apiUrl: string, origin: string): string {
  if (ib.push_url) return ib.push_url;
  const rel = ib.push_path.replace(/^\/api\/v1/, "");
  const base = apiUrl.replace(/\/$/, "");
  if (/^https?:\/\//i.test(base)) return base + rel;
  return origin.replace(/\/$/, "") + base + rel;
}

/** Ready-to-paste curl examples. The token goes ONLY in the Authorization header (the server refuses it in the URL). */
export function curlExamples(url: string, token: string): { json: string; csv: string; file: string } {
  const auth = `-H "Authorization: Bearer ${token}"`;
  return {
    json: `curl -X POST "${url}" \\\n  ${auth} \\\n  -H "Content-Type: application/json" \\\n  -H "X-Filename: orders.json" \\\n  --data '{"order_id": 1042, "total": 250.75}'`,
    csv: `curl -X POST "${url}" \\\n  ${auth} \\\n  -H "Content-Type: text/csv" \\\n  -H "X-Idempotency-Key: export-2026-10-27" \\\n  --data-binary @export.csv`,
    file: `curl -X POST "${url}" \\\n  ${auth} \\\n  -F "file=@report.pdf"`,
  };
}

/** Human size (base 1024, one decimal under 10). */
export function fmtBytes(n: number): string {
  if (!Number.isFinite(n) || n < 1024) return `${Math.max(0, Math.round(n || 0))} B`;
  const units = ["KB", "MB", "GB"];
  let v = n / 1024, i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

/** Form errors (i18n key suffixes under dataInbox.err.*); empty = valid. maxMb is the form value in MB. */
export function validateInbox(d: { name: string; folder: string; allowed: InboxKind[]; maxMb: number; trigger?: { enabled: boolean; instruction: string; maxPerHour: number } }, driveMaxMb = 25): string[] {
  const errs: string[] = [];
  const name = d.name.trim();
  if (!name) errs.push("name_required");
  else if ([...name].length > MAX_NAME) errs.push("name_too_long");
  if (d.allowed.length === 0) errs.push("kinds_required");
  if (!Number.isFinite(d.maxMb) || d.maxMb * 1024 * 1024 < MIN_MAX_BYTES || d.maxMb > driveMaxMb) errs.push("max_size");
  const f = d.folder.trim();
  if (f && /(^|\/)\.\.(\/|$)/.test(f)) errs.push("folder");
  if (d.trigger?.enabled) {
    const n = [...d.trigger.instruction.trim()].length;
    if (n === 0) errs.push("instruction_required");
    else if (n > MAX_INSTRUCTION) errs.push("instruction_too_long");
    if (!Number.isInteger(d.trigger.maxPerHour) || d.trigger.maxPerHour < 1 || d.trigger.maxPerHour > MAX_TRIGGER_PER_HOUR) errs.push("trigger_rate");
  }
  return errs;
}

/** The drive route that shows a pushed file. */
export const driveHref = (path: string) => `/files?path=${encodeURIComponent(path)}`;

export interface TriggerNames {
  offices: { id: string; name: string; general?: boolean }[];
  agents: { id: string; name: string }[];
}

export interface TriggerSummary {
  /** who the arrivals are handed to; null when the name is not known (yet) */
  target: { kind: "agent" | "office"; name: string } | null;
  /** the hourly cap that applies */
  perHour: number;
}

/**
 * The work goes to the chosen agent when there is one, otherwise to the chosen office (the general office when none
 * was chosen). A name that is not in the lists (not loaded, or not visible to this viewer) gives a null target.
 */
export function triggerSummary(trigger: InboxTrigger, names: TriggerNames): TriggerSummary {
  const perHour = Number.isInteger(trigger.max_per_hour) && trigger.max_per_hour > 0 ? trigger.max_per_hour : DEFAULT_TRIGGER_PER_HOUR;
  if (trigger.agent_id) {
    // A chosen agent that is not in the list is unknown, not silently replaced by the office.
    const agent = names.agents.find((a) => a.id === trigger.agent_id);
    return { target: agent ? { kind: "agent", name: agent.name } : null, perHour };
  }
  const office = trigger.office_id
    ? names.offices.find((o) => o.id === trigger.office_id)
    : names.offices.find((o) => o.general);
  return { target: office ? { kind: "office", name: office.name } : null, perHour };
}

/** The email webhook URL: the server's when it has one, otherwise composed like the push URL. */
export function emailUrlOf(ib: Pick<DataInbox, "email_url" | "email_path" | "push_url" | "push_path">, apiUrl: string, origin: string): string {
  if (ib.email_url) return ib.email_url;
  const rel = (ib.email_path || `${ib.push_path}/email`).replace(/^\/api\/v1/, "");
  const base = apiUrl.replace(/\/$/, "");
  if (/^https?:\/\//i.test(base)) return base + rel;
  return origin.replace(/\/$/, "") + base + rel;
}

/**
 * The URL to paste at the provider. Providers cannot send an Authorization header, so the token travels as the HTTP
 * Basic password of the URL ("https://inbound:TOKEN@host/..."), which the server accepts like a Bearer token.
 */
export function emailWebhookUrl(url: string, token: string): string {
  return url.replace(/^(https?:\/\/)/i, `$1inbound:${token}@`);
}

/** Splits what an admin typed (commas, semicolons, spaces, new lines) into allowlist entries and the ones that are not an address or domain. */
export function parseSenders(text: string): { entries: string[]; invalid: string[] } {
  const seen = new Set<string>();
  const entries: string[] = [];
  const invalid: string[] = [];
  const addr = /^[^\s@,;<>]+@[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/;
  const dom = /^@?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/;
  for (const raw of text.split(/[\s,;]+/)) {
    const v = raw.trim().toLowerCase();
    if (!v) continue;
    if (!addr.test(v) && !dom.test(v)) { invalid.push(raw.trim()); continue; }
    const norm = v.includes("@") && !v.startsWith("@") ? v : "@" + v.replace(/^@/, "");
    if (!seen.has(norm)) { seen.add(norm); entries.push(norm); }
  }
  return { entries, invalid };
}

/** Allowlist as shown in the field: one per line. */
export const sendersText = (list: string[] | undefined): string => (list ?? []).join("\n");

/** Errors of the email part of the form (i18n suffixes under dataInbox.err.*). */
export function validateEmail(d: { provider: EmailProvider; senders: string; signingKey: string }): string[] {
  const errs: string[] = [];
  const s = parseSenders(d.senders);
  if (s.invalid.length) errs.push("sender_invalid");
  if (s.entries.length > MAX_SENDER_ALLOW) errs.push("sender_too_many");
  if (d.signingKey.trim() && d.provider !== "mailgun") errs.push("signing_key_provider");
  else if (d.signingKey.trim() && d.signingKey.trim().length < 8) errs.push("signing_key_short");
  return errs;
}
