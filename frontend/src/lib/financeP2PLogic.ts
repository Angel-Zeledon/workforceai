/** Pure rules of the purchase-to-pay screens: the authority matrix (preview, «¿Quién aprobaría esto?»), the three-way match,
 *  the expense review and the auditor pack. Tested in financeP2PLogic.test.mjs. Contract: backend/internal/api/finance_p2p.go
 *  and finance_pack.go. The server decides and checks again; this only says what is missing before sending and how to read
 *  what it answered. */

export interface AuthorityIssue { severity: "error" | "warning"; code: string; row?: number; args?: Record<string, string> }
export interface AuthorityRow {
  source?: number; commitment: string; commit_text?: string; dept_text?: string; min: number; max: number; unlimited: boolean; currency: string; level: number; label: string;
}
export interface AuthorityView {
  rows: AuthorityRow[]; issues: AuthorityIssue[]; can_import: boolean; errors: number; warnings: number;
  rates?: Record<string, number>; window_days: number; imported_by?: string; imported_at?: string;
}
export interface ChainStep {
  level: number; approver: { kind: string; ref?: string }; sheet?: string; row?: number; min: number; max: number; unlimited?: boolean; currency?: string; dept?: string;
}
export interface AuthorityChain {
  steps: ChainStep[]; fallback: boolean; compared: number; reason?: string; reason_args?: Record<string, string>;
  amount: number; prior?: number; currency: string; window_days?: number;
}

export type MatchStatus = "matched" | "within_tolerance" | "blocked";
export interface MatchReason { code: string; line?: string; args?: Record<string, string>; status: MatchStatus; variance?: number }
export interface MatchOutcome {
  result: { status: MatchStatus; reasons: MatchReason[]; currency: string; exception_amount: number; invoice_total: number; needs_approver: boolean };
  approver?: AuthorityChain; registered: boolean;
}
export interface ToleranceRule { percent?: number; absolute?: number; either?: boolean }
export interface Tolerances { default: { price: ToleranceRule; qty: ToleranceRule; tax: ToleranceRule }; by_category?: Record<string, unknown>; fx_percent?: number }

export interface ExpenseFinding { row: number; person: string; kind: string; severity: "block" | "review"; amount: number; limit?: number; args?: Record<string, string>; advisor?: boolean }
export interface ExpenseReview {
  policy: { country: string; currency: string }; blocking: number; review: number;
  result: { lines: number; total: number; findings: ExpenseFinding[] };
}

const ISSUE_CODES = new Set([
  "no_header", "too_many", "unknown_commitment", "unknown_dept", "bad_currency", "bad_amount", "negative", "min_gt_max", "bad_level", "unknown_approver", "empty",
  "gap_from_zero", "overlap", "shared_edge", "gap", "no_top", "duplicate",
]);
/** i18n key of the sentence that explains a problem of the sheet in the language of the person ("" for a code this version does not know). */
export const issueKey = (code: string, args?: Record<string, string>): string => {
  if (!ISSUE_CODES.has(code)) return "";
  return code === "overlap" && args?.unlimited ? "fp.issue.overlap_unlimited" : `fp.issue.${code}`;
};
/** Values of a sentence for t(): the scope of the sheet as {ctx} («kind» in dept (currency)) and the server's own values as they came. */
export const issueParams = (args: Record<string, string> | undefined, ctx: (kind: string, dept: string, currency: string) => string): Record<string, string> => {
  const a = args ?? {};
  return { ...a, ctx: ctx(a.kind ?? "", a.dept ?? "", a.currency ?? "") };
};
/** Positional values of a sentence ("1", "2"...) as the {a1}, {a2} placeholders of the translations. */
export const posParams = (args?: Record<string, string>): Record<string, string> => {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(args ?? {})) out[/^\d+$/.test(k) ? `a${k}` : k] = v;
  return out;
};
/** Key of the sentence of a step of the chain: the band that decided it. */
export const stepBandKey = (st: ChainStep): string => (st.unlimited ? "fp.who.band.up" : "fp.who.band");
export const roleKey = (kind: string): string => (["direction", "budget_owner", "dept_lead", "parent_lead", "person", "position"].includes(kind) ? `fp.role.${kind}` : "fp.role.other");
const REASONS_OF_FALLBACK = new Set(["no_matrix", "bad_amount", "no_rows", "no_band", "no_rate"]);
export const chainReasonKey = (c: AuthorityChain): string => (c.fallback && c.reason && REASONS_OF_FALLBACK.has(c.reason) ? `fp.who.reason.${c.reason}` : "");

const REASON_CODES = new Set([
  "no_invoice_lines", "no_po", "duplicate_invoice", "possible_duplicate", "supplier_mismatch", "currency_no_rate", "fx_drift", "currency_unknown",
  "invoice_total_mismatch", "no_receipt", "line_not_in_po", "negative", "qty_over_received_tolerated", "qty_over_received", "received_over_order",
  "qty_over_order_tolerated", "qty_over_order", "price_tolerated", "price_over", "price_under", "tax_rate", "tax_tolerated", "tax_diff", "tax_not_in_po",
  "order_total_tolerated", "order_total_over",
]);
export const reasonKey = (code: string): string => (REASON_CODES.has(code) ? `fp.reason.${code}` : "");

const EXPENSE_KINDS = new Set(["over_day", "over_item", "no_receipt", "no_fiscal", "unknown_category", "currency", "duplicate", "negative", "photo_doubt"]);
export const expenseKey = (kind: string): string => (EXPENSE_KINDS.has(kind) ? `fp.exp.${kind}` : "");

export type Tone = "ok" | "warn" | "err";
export const statusTone = (s: MatchStatus): Tone => (s === "matched" ? "ok" : s === "within_tolerance" ? "warn" : "err");
export const statusKey = (s: MatchStatus): string => `fp.match.${s}`;

/** The amount as typed («1,250.50», «1 250,5», «$ 300») or null when it is not a positive number. */
export function parseAmount(raw: string): number | null {
  let s = raw.replace(/[^\d.,-]/g, "");
  if (!s) return null;
  const lastDot = s.lastIndexOf("."), lastComma = s.lastIndexOf(",");
  if (lastDot >= 0 && lastComma >= 0) s = lastDot > lastComma ? s.replace(/,/g, "") : s.replace(/\./g, "").replace(",", ".");
  else if (lastComma >= 0) s = /,\d{1,2}$/.test(s) ? s.replace(",", ".") : s.replace(/,/g, "");
  const n = Number(s);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/** What is missing to ask «¿Quién aprobaría esto?»: the i18n key, "" when it can go. */
export function whoProblem(type: string, amount: string): string {
  if (!type.trim()) return "fp.who.err.type";
  return parseAmount(amount) === null ? "fp.who.err.amount" : "";
}

/** A percentage typed by a person (0-100); null when it is not one. */
export function parsePercent(raw: string): number | null {
  const n = Number(raw.replace("%", "").replace(",", ".").trim());
  return raw.trim() !== "" && Number.isFinite(n) && n >= 0 && n <= 100 ? n : null;
}

/** The tolerance form to the body of PUT /finance/tolerances; null when something is not a number. */
export function toleranceBody(f: { pricePct: string; priceAbs: string; either: boolean; qtyPct: string; taxAbs: string; fxPct: string }): Tolerances | null {
  const pp = parsePercent(f.pricePct), qp = parsePercent(f.qtyPct), fx = parsePercent(f.fxPct);
  const pa = parseAmount(f.priceAbs || "0") ?? (Number(f.priceAbs || 0) === 0 ? 0 : null);
  const ta = parseAmount(f.taxAbs || "0") ?? (Number(f.taxAbs || 0) === 0 ? 0 : null);
  if (pp === null || qp === null || fx === null || pa === null || ta === null) return null;
  return { default: { price: { percent: pp, absolute: pa, either: f.either }, qty: { percent: qp }, tax: { absolute: ta } }, fx_percent: fx };
}

/** Rows of the sheet with an error first, then warnings; the rest keep their order. */
export function sortIssues(list: AuthorityIssue[]): AuthorityIssue[] {
  const rank = (i: AuthorityIssue) => (i.severity === "error" ? 0 : 1);
  return [...list].sort((a, b) => rank(a) - rank(b) || (a.row ?? 0) - (b.row ?? 0));
}

/** The reasons of a blocked invoice first, then the tolerated ones. */
export function sortReasons(list: MatchReason[]): MatchReason[] {
  const rank = (r: MatchReason) => (r.status === "blocked" ? 0 : r.status === "within_tolerance" ? 1 : 2);
  return [...list].sort((a, b) => rank(a) - rank(b));
}

/** A note to release an exception must be a real sentence (the server asks for the same length). */
export const exceptionNoteProblem = (note: string): string => (note.trim().replace(/\s+/g, " ").length < 10 ? "fp.exc.err.note" : "");

export const periodOk = (p: string): boolean => /^\d{4}(-(0[1-9]|1[0-2]|Q[1-4]))?$/i.test(p.trim());

/** Findings that stop the report first. */
export function sortFindings(list: ExpenseFinding[]): ExpenseFinding[] {
  const rank = (f: ExpenseFinding) => (f.severity === "block" ? 0 : 1);
  return [...list].sort((a, b) => rank(a) - rank(b) || a.row - b.row);
}

export const money = (n: number, cur?: string): string => `${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}${cur ? ` ${cur}` : ""}`;

/** Sentence of a reason of the match, the one that sums the outcome up, and the sentence of an expense finding. */
export const reasonDetailKey = (code: string): string => (REASON_CODES.has(code) ? `fp.reason.${code}.d` : "");
export const matchSummaryKey = (status: MatchStatus): string => `fp.match.sum.${status}`;
export const expenseDetailKey = (kind: string): string => (kind !== "photo_doubt" && EXPENSE_KINDS.has(kind) ? `fp.exp.${kind}.d` : "");
const DOUBTS = new Set(["no_text", "no_date", "no_total_word", "no_amount", "no_category", "not_image", "ocr_off", "budget", "no_provider", "read_failed"]);
export const doubtKey = (code: string): string => (DOUBTS.has(code) ? `fp.exp.doubt.${code}` : "");
