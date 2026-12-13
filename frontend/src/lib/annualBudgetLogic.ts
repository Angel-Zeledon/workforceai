/** Pure logic of «Presupuesto anual» (tests: annualBudgetLogic.test.mjs). Mirrors procurement.Validate so the screen warns early; the server is authoritative. Money is cents. */

export interface AbLine { dept_id: string; annual_cents: number; months_cents: number[] }
export interface AbPlan { fiscal_year: number; start_month: number; currency: string; total_cents: number; status: "draft" | "approved"; lines: AbLine[]; updated_by: string; approved_by?: string; approved_at?: string; updated_at: string }
export interface AbMonth { period: string; plan_cents: number; spent_cents?: number | null; closed?: boolean }
export interface AbDeptRow { dept_id: string; annual_cents: number; months: AbMonth[]; spent_cents: number }
export interface AbView { plan: AbPlan | null; departments?: AbDeptRow[]; can_edit: boolean }
export interface Invoice {
  id: string; number: string; po_number: string; currency: string; issue_date: string; due_date: string; payment_terms_days: number; period_from?: string; period_to?: string;
  amount_cents: number; tax_cents: number; total_cents: number; legal_name: string; tax_id: string; status: "issued" | "paid" | "void"; paid_at?: string; payment_ref?: string; void_reason?: string; overdue: boolean; days_overdue?: number;
}

/** Whole or decimal text («1234,56») to cents; null when it is not a non-negative amount. */
export function parseMoney(s: string): number | null {
  const t = s.trim().replace(/\s/g, "").replace(",", ".");
  if (t === "") return 0;
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  return Math.round(Number(t) * 100);
}

export function moneyText(cents: number): string { return (cents / 100).toFixed(2).replace(/\.00$/, ""); }

/** The annual amount in 12 months, the remainder cents going to the first months (as the server does). */
export function evenSplit(annual: number): number[] {
  const base = Math.floor(annual / 12), rest = annual - base * 12;
  return Array.from({ length: 12 }, (_, i) => base + (i < rest ? 1 : 0));
}

export const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);

export interface DeptNode { id: string; parent_id?: string }

export type AbProblem = { key: string; dept?: string };

/** What breaks the rules, in the order the server checks them. */
export function planProblems(total: number, lines: AbLine[], nodes: DeptNode[]): AbProblem[] {
  const out: AbProblem[] = [];
  const parent = new Map(nodes.map((n) => [n.id, n.parent_id ?? ""]));
  const by = new Map(lines.map((l) => [l.dept_id, l]));
  for (const l of lines) if (sum(l.months_cents) > l.annual_cents) out.push({ key: "ab.err.months", dept: l.dept_id });
  const nearest = (d: string): string => { let cur = d; for (let g = 0; g < 64; g++) { const p = parent.get(cur) ?? ""; if (!p) return ""; if (by.has(p)) return p; cur = p; } return ""; };
  let top = 0;
  const kids = new Map<string, { annual: number; months: number[] }>();
  for (const l of lines) {
    const p = nearest(l.dept_id);
    if (!p) { top += l.annual_cents; continue; }
    const a = kids.get(p) ?? { annual: 0, months: new Array<number>(12).fill(0) };
    a.annual += l.annual_cents; l.months_cents.forEach((m, i) => { a.months[i] += m; }); kids.set(p, a);
  }
  if (top > total) out.push({ key: "ab.err.total" });
  for (const [p, a] of kids) {
    const pl = by.get(p)!;
    if (a.annual > pl.annual_cents) out.push({ key: "ab.err.children", dept: p });
    else if (a.months.some((m, i) => m > (pl.months_cents[i] ?? 0))) out.push({ key: "ab.err.childMonth", dept: p });
  }
  return out;
}

/** The server-side refusals of the budget in plain words (its own text is technical and not shown). */
export function budgetErrorKey(status: number, code: string | undefined, action: "save" | "approve" | "reopen"): string | undefined {
  if (action === "approve" && status === 403) return "ab.err.sameApprover";
  if (status === 409) return action === "save" ? "ab.err.approvedLocked" : action === "approve" ? "ab.err.approveConflict" : "ab.err.reopenConflict";
  if (status === 403) return "ab.err.forbidden";
  if (code === "invalid" && action === "save") return "ab.err.invalid";
  return undefined;
}

/** The calendar months (1..12) of the fiscal year, given its first month. */
export function fiscalMonths(startMonth: number): number[] { return Array.from({ length: 12 }, (_, i) => ((startMonth - 1 + i) % 12) + 1); }

/** Share of the plan already spent, capped for the bar. */
export function spentPct(spent: number, plan: number): number { return plan <= 0 ? (spent > 0 ? 100 : 0) : Math.min(100, Math.round((spent / plan) * 100)); }

/** The reopen reason must say something. */
export function reopenProblem(reason: string): string { return reason.trim().length < 10 ? "ab.err.reason" : ""; }

export function invoiceTone(i: Pick<Invoice, "status" | "overdue">): "ok" | "warn" | "mute" | "err" {
  if (i.status === "paid") return "ok";
  if (i.status === "void") return "mute";
  return i.overdue ? "err" : "warn";
}

export function invoiceTotals(list: Invoice[]): { open_cents: number; overdue_cents: number; overdue: number } {
  let open = 0, od = 0, n = 0;
  for (const i of list) if (i.status === "issued") { open += i.total_cents; if (i.overdue) { od += i.total_cents; n++; } }
  return { open_cents: open, overdue_cents: od, overdue: n };
}
