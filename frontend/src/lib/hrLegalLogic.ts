/** Pure logic of «Jurídico y RR. HH.» (tests: hrLegalLogic.test.mjs). The server decides who may see and do what
 * (backend/internal/hrlegal); this file only orders, classifies and names the i18n key of what to say (the words live in
 * lib/i18n/{es,en,pt}.json under «hl.*»). */

export interface Contract {
  id: string; dept_id: string; title: string; parties: string[]; start: string; end: string; term_months: number; notice_days: number;
  auto_renew: boolean; amount: number; currency: string; owner: string; source: string; citations: Record<string, string>;
  confirmed: boolean; status: string; notice_deadline: string; days_to_notice?: number; no_owner: boolean; urgent: boolean;
}
export interface Extracted {
  parties: string[]; start: string; end: string; term_months: number; notice_days: number; auto_renew: boolean; amount: number; currency: string;
  citations: Record<string, string>; missing: string[];
}
export interface Finding { code: string; severity: "alert" | "warning" | "info"; employee: string; message: string; key?: string; args?: string[]; needs_other?: boolean; resolved: boolean }
export interface PayReview { id: string; period: string; employees: number; compared_with: string; findings: Finding[]; notes: string[]; note_codes?: string[] }
export interface PackStatus {
  agent_id: string; agent_name: string; affects_employment: boolean; version: number; delivered: boolean; stale: boolean; blocks: boolean;
}
export interface CaseRow { id: string; type: string; title: string; status: string; legal_hold: boolean; owner: string }
export interface Envelope { id: string; title: string; status: string; provider: string; doc_type: string; signed_path?: string; error?: string }

export interface Msg { key: string; p?: Record<string, string | number> }
export type Tone = "ok" | "warn" | "bad" | "mute";

const CASE_TYPES = ["investigation", "litigation"];
export const caseTypes = (): string[] => [...CASE_TYPES];
export const caseTypeKey = (type: string): string => (CASE_TYPES.includes(type) ? `hl.k.type.${type}` : "hl.k.type.other");

const ENVELOPE = ["draft", "sent", "signed", "declined", "expired", "failed"];
export const envelopeKey = (e: Pick<Envelope, "status">): string => (ENVELOPE.includes(e.status) ? `hl.s.st.${e.status}` : "hl.s.st.other");

const FINDINGS = ["duplicate_employee", "shared_account", "bad_account", "no_account", "no_deductions", "net_mismatch", "below_minimum",
  "salary_change_no_record", "salary_jump", "bank_change", "new_employee", "missing_employee"];
export const findingKey = (code: string): string => (FINDINGS.includes(code) ? `hl.f.${code}` : "hl.f.other");

const SEV_RANK = { alert: 0, warning: 1, info: 2 } as const;

/** Exceptions most serious first, the ones already checked last. */
export function orderFindings(fs: Finding[]): Finding[] {
  return [...fs].map((f, i) => ({ f, i })).sort((a, b) => Number(a.f.resolved) - Number(b.f.resolved) || SEV_RANK[a.f.severity] - SEV_RANK[b.f.severity] || a.i - b.i).map((x) => x.f);
}

export function findingSummary(r: Pick<PayReview, "findings">): Msg {
  const open = r.findings.filter((f) => !f.resolved);
  if (open.length === 0) return { key: "hl.p.sum.none" };
  return { key: "hl.p.sum.open", p: { n: open.length, alerts: open.filter((f) => f.severity === "alert").length } };
}

/** The notice deadline in words: «faltan 12 días», «es hoy», «pasó hace 3 días». */
export function noticeMsg(days: number | undefined): Msg {
  if (days === undefined) return { key: "hl.notice.none" };
  if (days === 0) return { key: "hl.notice.today" };
  if (days > 0) return { key: days === 1 ? "hl.notice.left1" : "hl.notice.left", p: { n: days } };
  return { key: days === -1 ? "hl.notice.past1" : "hl.notice.past", p: { n: -days } };
}

export function contractTone(c: Pick<Contract, "confirmed" | "days_to_notice" | "status">): Tone {
  if (c.status === "renewed" || c.status === "ended") return "mute";
  if (!c.confirmed) return "warn";
  if (c.days_to_notice === undefined) return "mute";
  if (c.days_to_notice < 0) return "bad";
  return c.days_to_notice <= 30 ? "warn" : "ok";
}

const MISSING = ["parties", "start", "end", "notice", "auto_renew"];
/** What the extraction did not find (nothing is guessed): the keys of the items, empty when it found everything. */
export function missingKeys(x: Pick<Extracted, "missing">): string[] {
  return x.missing.map((m) => (MISSING.includes(m) ? `hl.missing.${m}` : "hl.missing.other"));
}

/** A pack has to be delivered before an agent that affects employment goes live (when the company asks for it). */
export function packBadge(p: Pick<PackStatus, "affects_employment" | "delivered" | "stale" | "blocks">): { key: string; tone: Tone } {
  if (!p.affects_employment) return { key: "hl.pack.none", tone: "mute" };
  if (p.delivered && p.stale) return { key: "hl.pack.stale", tone: "warn" };
  if (p.delivered) return { key: "hl.pack.ok", tone: "ok" };
  return { key: p.blocks ? "hl.pack.blocks" : "hl.pack.missing", tone: "bad" };
}

/** What a screen says when the server answered «not yours» (404 hides what the person may not know exists); "" = other. */
export function deniedKey(status: number): string {
  return status === 403 || status === 404 ? `hl.denied.${status}` : "";
}

/** People of the offices, once each, by name: the choices of the owner and the circle pickers. */
export interface PersonOpt { user_id: string; name: string }
export function peopleOf(offices: { members: PersonOpt[]; leads: PersonOpt[] }[]): PersonOpt[] {
  const seen = new Map<string, PersonOpt>();
  for (const o of offices) for (const p of [...o.leads, ...o.members]) if (!seen.has(p.user_id)) seen.set(p.user_id, p);
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** The name of a person, or a neutral word, never the raw id. */
export function nameOf(people: PersonOpt[], id: string, fallback: string): string {
  return people.find((p) => p.user_id === id)?.name ?? fallback;
}

/** The departments that do the work of this page: Legal and RR. HH. («Mi departamento» links to the page from them). */
const HR_LEGAL = /(^|\s)(legal|jur[ií]dic[oa]?|rr\.?\s?hh\.?|recursos humanos|human resources|hr|people|rh|recursos humanos)(\s|$|[›>])/i;
export function isHrLegalOffice(name: string): boolean {
  return HR_LEGAL.test(name.trim());
}
