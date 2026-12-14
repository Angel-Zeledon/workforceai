/** Pure rules of the purchase-to-pay screens: the authority matrix (preview, «¿Quién aprobaría esto?»), the three-way match,
 *  the expense review and the auditor pack. Tested in financeP2PLogic.test.mjs. Contract: backend/internal/api/finance_p2p.go
 *  and finance_pack.go. The server decides and checks again; this only says what is missing before sending and how to read
 *  what it answered. */

export interface AuthorityIssue { severity: "error" | "warning"; code: string; row?: number; text: string }
export interface AuthorityRow {
  source?: number; commitment: string; commit_text?: string; dept_text?: string; min: number; max: number; unlimited: boolean; currency: string; level: number; label: string;
}
export interface AuthorityView {
  rows: AuthorityRow[]; issues: AuthorityIssue[]; can_import: boolean; errors: number; warnings: number;
  rates?: Record<string, number>; window_days: number; imported_by?: string; imported_at?: string;
}
export interface ChainStep { level: number; label: string; row?: number; why: string }
export interface AuthorityChain { steps: ChainStep[]; explanation: string[]; fallback: boolean; compared: number }

export type MatchStatus = "matched" | "within_tolerance" | "blocked";
export interface MatchReason { code: string; line?: string; text: string; status: MatchStatus; variance?: number }
export interface MatchOutcome {
  result: { status: MatchStatus; reasons: MatchReason[]; summary: string; currency: string; exception_amount: number; invoice_total: number; needs_approver: boolean };
  approver?: AuthorityChain; registered: boolean;
}
export interface ToleranceRule { percent?: number; absolute?: number; either?: boolean }
export interface Tolerances { default: { price: ToleranceRule; qty: ToleranceRule; tax: ToleranceRule }; by_category?: Record<string, unknown>; fx_percent?: number }

export interface ExpenseFinding { row: number; person: string; kind: string; severity: "block" | "review"; amount: number; limit?: number; message: string; advisor?: boolean }
export interface ExpenseReview {
  policy: { country: string; currency: string }; blocking: number; review: number;
  result: { lines: number; total: number; findings: ExpenseFinding[] };
}

const ISSUE_CODES = new Set(["gap_from_zero", "overlap", "shared_edge", "gap", "no_top", "duplicate"]);
/** i18n key that explains a problem of the sheet in the language of the person; "" when only the server's own sentence exists. */
export const issueKey = (code: string): string => (ISSUE_CODES.has(code) ? `fp.issue.${code}` : "");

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
