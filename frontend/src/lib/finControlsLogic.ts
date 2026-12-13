/** Pure rules of the screens of the financial controls (collections, client onboarding, hiring pay transparency).
 *  Tested in finControlsLogic.test.mjs. Contract: backend/internal/api/fincontrols.go. The server decides and checks
 *  everything again; this only reads what it answered and says what is missing before sending. */

export interface FinPromise { id: string; date: string; amount: number; status: string }
export interface FinDispute { reason: string; status: string; opened_by: string; routed_to: string; resolved_by?: string; note?: string }
export interface FinInvoice { id: string; customer: string; amount?: number; currency?: string; due_date?: string; dispute?: FinDispute; promises?: FinPromise[] }

export type InvoiceState = "dispute" | "promise" | "broken" | "clear";

/** What a person needs to know about an invoice: in dispute (collection paused), promised (the cadence waits), broken promise, or nothing special. */
export function invoiceState(inv: FinInvoice, today: string): InvoiceState {
  if (inv.dispute && inv.dispute.status === "open") return "dispute";
  const open = (inv.promises ?? []).filter((p) => p.status === "open");
  if (open.length === 0) return "clear";
  return open.some((p) => p.date.slice(0, 10) < today) ? "broken" : "promise";
}

/** Sorts what needs attention first: disputes, then broken promises, then promises, then the rest; stable by number. */
export function sortInvoices(list: FinInvoice[], today: string): FinInvoice[] {
  const rank: Record<InvoiceState, number> = { dispute: 0, broken: 1, promise: 2, clear: 3 };
  return [...list].sort((a, b) => rank[invoiceState(a, today)] - rank[invoiceState(b, today)] || a.id.localeCompare(b.id));
}

export const isDay = (v: string): boolean => /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(Date.parse(`${v}T00:00:00Z`));

/** The i18n key of the first thing missing to open a dispute, "" when it can go. */
export function disputeProblem(invoice: string, reason: string): string {
  if (invoice.replace(/[^A-Za-z0-9]/g, "").length < 3) return "fin.err.invoice";
  if (reason.trim().length < 5) return "fin.err.reason";
  return "";
}

/** Closing a dispute needs a written resolution (the server asks for the same length). */
export function resolveProblem(note: string): string {
  return note.trim().length < 10 ? "fin.err.note" : "";
}

export function promiseProblem(invoice: string, date: string, amount: string, today: string): string {
  if (invoice.replace(/[^A-Za-z0-9]/g, "").length < 3) return "fin.err.invoice";
  if (!isDay(date) || date < today) return "fin.err.date";
  if (!(Number(amount) > 0)) return "fin.err.amount";
  return "";
}

// ---- clients ----

/** missing are codes of the server (screening_none, screening_match, screening_blocked, screening_unverified, screening_overdue, fiscal_none, fiscal_errors, credit_none). */
export interface Readiness { ready: boolean; missing?: string[] }

/** The i18n keys that say the codes of the server in the language of the person. */
export const missingKey = (code: string): string => `fin.missing.${code}`;
export const problemKey = (code: string): string => `fin.fiscal.problem.${code}`;
export const warningKey = (code: string): string => `fin.fiscal.warning.${code}`;
export const disclaimerKey = (code?: string): string => `fin.disc.${code === "id_presence_only" ? "id_presence_only" : "mx_format_only"}`;
export interface ScreeningInfo { status: string; next_review?: string; resolution?: { decision: string } }
export interface FinCustomer {
  key: string; name: string; country?: string; tax_id?: string; high_risk?: boolean;
  fiscal?: { valid: boolean; level: string; problem_codes?: string[]; warning_codes?: string[]; disclaimer_code?: string };
  screening?: ScreeningInfo; credit?: { amount: number; currency: string; approved_by: string }; readiness: Readiness;
}

export type Tone = "ok" | "warn" | "err" | "mute";

/** The label key and tone of a screening status. «unverified» is never shown as clear: it says nothing was checked. */
export function screeningLabel(s?: ScreeningInfo): { key: string; tone: Tone } {
  if (!s) return { key: "fin.screen.none", tone: "mute" };
  switch (s.status) {
    case "clear": return { key: "fin.screen.clear", tone: "ok" };
    case "cleared": return { key: "fin.screen.cleared", tone: "ok" };
    case "potential_match": return { key: "fin.screen.match", tone: "warn" };
    case "blocked": return { key: "fin.screen.blocked", tone: "err" };
    case "accepted_unverified": return { key: "fin.screen.accepted", tone: "warn" };
    default: return { key: "fin.screen.unverified", tone: "warn" };
  }
}

/** A coincidence or an unverified result needs a person of compliance. */
export const needsCompliance = (s?: ScreeningInfo): boolean => !!s && (s.status === "potential_match" || s.status === "unverified");

export function customerProblem(name: string, taxId: string, country: string): string {
  if (name.trim().length < 2) return "fin.err.name";
  if (country && !/^[A-Za-z]{2}$/.test(country.trim())) return "fin.err.country";
  if (taxId.trim() !== "" && taxId.trim().length < 5) return "fin.err.taxId";
  return "";
}

export function creditProblem(amount: string, currency: string): string {
  if (!(Number(amount) > 0)) return "fin.err.amount";
  if (!/^[A-Za-z]{3}$/.test(currency.trim())) return "fin.err.currency";
  return "";
}

export interface FiscalDraft { name: string; rfc: string; regime: string; postal_code: string; cfdi_use: string }
export const emptyFiscal = (): FiscalDraft => ({ name: "", rfc: "", regime: "", postal_code: "", cfdi_use: "" });

/** Only what is plainly missing: the format of each field is judged by the server (and says it is format only). */
export function fiscalProblem(d: FiscalDraft): string {
  if (d.name.trim().length < 2) return "fin.err.name";
  if (d.rfc.trim().length < 12) return "fin.err.rfc";
  if (!/^\d{3}$/.test(d.regime.trim())) return "fin.err.regime";
  if (!/^\d{5}$/.test(d.postal_code.trim())) return "fin.err.postal";
  return "";
}

/** Customers that are not ready to be invoiced, first. */
export function sortCustomers(list: FinCustomer[]): FinCustomer[] {
  return [...list].sort((a, b) => Number(a.readiness.ready) - Number(b.readiness.ready) || a.name.localeCompare(b.name));
}

// ---- hiring ----

export interface FinConfig { hiring: { range_before_interview?: boolean; posting_range_countries?: string[]; default_country?: string } }

/** The interview range rule is ON unless the company turned it off explicitly. */
export const rangeBeforeInterview = (c?: FinConfig | null): boolean => c?.hiring?.range_before_interview !== false;

/** «es, mx;ES co» -> ["CO","ES","MX"] (two letters each, no repeats, in order); anything else is dropped and reported. */
export function parseCountries(raw: string): { codes: string[]; bad: string[] } {
  const codes: string[] = [];
  const bad: string[] = [];
  for (const part of raw.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean)) {
    if (/^[A-Za-z]{2}$/.test(part)) { const c = part.toUpperCase(); if (!codes.includes(c)) codes.push(c); }
    else bad.push(part);
  }
  return { codes: codes.sort(), bad };
}
