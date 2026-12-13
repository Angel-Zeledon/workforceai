/** Export of the audit trail to the company's security systems (backend/internal/api/siem.go). Pure logic of the screen:
 *  what a destination looks like, how late it is, what to tell IT. The server decides and keeps the cursor; this only reads. */

export const SINK_KINDS = ["otlp", "syslog", "webhook"] as const;
export type SinkKind = (typeof SINK_KINDS)[number];
export const PII_MODES = ["mask", "strict", "allow"] as const;
export type PiiMode = (typeof PII_MODES)[number];

export interface SinkView {
  id: string; kind: SinkKind; name: string; url: string; pii: PiiMode; enabled: boolean; has_secret: boolean;
  status: "new" | "ok" | "failing" | "tampered" | "paused"; last_error: string; fail_streak: number; next_attempt: string; last_ok_at?: string;
  delivered: number; cursor_seq: number; head_seq: number; lag_entries: number; lag_seconds: number; broken_seq?: number; broken_reason?: string;
}
export interface SiemView { sinks: SinkView[]; kinds: SinkKind[]; pii_modes: PiiMode[] }

const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
const str = (v: unknown): string => (typeof v === "string" ? v : "");
const STATUSES = ["new", "ok", "failing", "tampered", "paused"] as const;

export function readSink(raw: unknown): SinkView {
  const r = (raw ?? {}) as Record<string, unknown>;
  const kind = (SINK_KINDS as readonly string[]).includes(str(r.kind)) ? (r.kind as SinkKind) : "webhook";
  const pii = (PII_MODES as readonly string[]).includes(str(r.pii)) ? (r.pii as PiiMode) : "mask";
  const status = (STATUSES as readonly string[]).includes(str(r.status)) ? (r.status as SinkView["status"]) : "new";
  return {
    id: str(r.id), kind, name: str(r.name), url: str(r.url), pii, enabled: r.enabled !== false, has_secret: r.has_secret === true, status,
    last_error: str(r.last_error), fail_streak: num(r.fail_streak), next_attempt: str(r.next_attempt), last_ok_at: str(r.last_ok_at) || undefined,
    delivered: num(r.delivered), cursor_seq: num(r.cursor_seq), head_seq: num(r.head_seq), lag_entries: num(r.lag_entries), lag_seconds: num(r.lag_seconds),
    broken_seq: num(r.broken_seq) || undefined, broken_reason: str(r.broken_reason) || undefined,
  };
}

export function readSiem(raw: unknown): SiemView {
  const r = (raw ?? {}) as Record<string, unknown>;
  const list = Array.isArray(r.sinks) ? r.sinks : [];
  return { sinks: list.map(readSink), kinds: [...SINK_KINDS], pii_modes: [...PII_MODES] };
}

/** How late a destination is, as a number and a unit the screen words in the person's language. */
export function lagParts(seconds: number): { unit: "none" | "s" | "m" | "h" | "d"; n: number } {
  const s = Math.max(0, Math.round(seconds));
  if (s < 5) return { unit: "none", n: 0 };
  if (s < 90) return { unit: "s", n: s };
  if (s < 5400) return { unit: "m", n: Math.round(s / 60) };
  if (s < 129600) return { unit: "h", n: Math.round(s / 3600) };
  return { unit: "d", n: Math.round(s / 86400) };
}

export type Tone = "ok" | "warn" | "bad" | "idle";
/** Colour of the state: a failing or late destination is amber, a broken chain is red, a paused one is quiet. */
export function sinkTone(s: Pick<SinkView, "status" | "lag_seconds">): Tone {
  if (s.status === "tampered") return "bad";
  if (s.status === "failing") return "warn";
  if (s.status === "paused" || s.status === "new") return "idle";
  return s.lag_seconds > 600 ? "warn" : "ok";
}

const BROKEN = ["hash_mismatch", "gap", "prev_hash_mismatch", "org_mismatch", "head_behind", "head_rewritten", "head_ahead"];
/** i18n key of the plain sentence that explains why the chain was found broken. */
export const brokenKey = (reason?: string): string => `siem.broken.${reason && BROKEN.includes(reason) ? reason : "other"}`;

const FAIL = ["http_400", "http_401", "http_403", "http_404", "http_429", "http_500", "http_502", "http_503", "timeout", "tls_error", "network_error", "address_not_allowed",
  "url_not_allowed", "secret_unavailable", "read_error", "bad_ca"];
/** i18n key of the plain sentence for the last delivery failure. The code is never shown. */
export function failKey(code: string): string {
  if (FAIL.includes(code)) return `siem.fail.${code}`;
  if (/^http_5\d\d$/.test(code)) return "siem.fail.http_500";
  if (/^http_4\d\d$/.test(code)) return "siem.fail.http_400";
  return "siem.fail.other";
}

export interface SinkForm { kind: SinkKind; name: string; url: string; pii: PiiMode; token: string; signing_secret: string; ca_pem: string; from_start: boolean }
export const emptyForm = (): SinkForm => ({ kind: "webhook", name: "", url: "", pii: "mask", token: "", signing_secret: "", ca_pem: "", from_start: false });

/** The destination form is complete? Returns the i18n keys of what is missing (none: ready to send). */
export function formProblems(f: SinkForm): string[] {
  const out: string[] = [];
  if (!f.name.trim()) out.push("siem.form.needName");
  const u = f.url.trim();
  if (f.kind === "syslog") { if (!/^[A-Za-z0-9.\-]+:\d{2,5}$/.test(u)) out.push("siem.form.needHostPort"); }
  else if (!/^https:\/\/[^\s/]+/.test(u)) out.push("siem.form.needHttps");
  return out;
}

/** The body of the create call: only what the server needs; empty credentials are left out. */
export function createBody(f: SinkForm): Record<string, unknown> {
  const body: Record<string, unknown> = { kind: f.kind, name: f.name.trim(), url: f.url.trim(), pii: f.pii, from_start: f.from_start };
  if (f.token.trim() && f.kind !== "syslog") body.headers = { Authorization: f.token.trim().startsWith("Bearer ") || f.token.includes(" ") ? f.token.trim() : `Bearer ${f.token.trim()}` };
  if (f.signing_secret.trim() && f.kind === "webhook") body.signing_secret = f.signing_secret.trim();
  if (f.ca_pem.trim() && f.kind === "syslog") body.ca_pem = f.ca_pem.trim();
  return body;
}
