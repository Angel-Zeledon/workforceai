/** Logic of the department budget table (Administración → Gasto). Pure: no React, no network. */

export type DeptStatus = "no_limit" | "ok" | "warning" | "over";

export interface DeptRow { limit_usd: number; month_spend_usd: number; status?: string }

/** Status of a department from its spend and budget (the server sends it; this keeps the screen right when it does not). */
export function deptStatus(d: DeptRow): DeptStatus {
  if (!(d.limit_usd > 0)) return "no_limit";
  const pct = (d.month_spend_usd / d.limit_usd) * 100;
  if (pct >= 100) return "over";
  if (pct >= 80) return "warning";
  return "ok";
}

/** Width (0-100) of the progress bar. */
export function barWidth(d: DeptRow): number {
  if (!(d.limit_usd > 0)) return 0;
  return Math.max(0, Math.min(100, (d.month_spend_usd / d.limit_usd) * 100));
}

/** Share of the department's spend that one agent used (0-100, whole number). */
export function agentShare(agentSpend: number, deptSpend: number): number {
  return deptSpend > 0 ? Math.round((agentSpend / deptSpend) * 100) : 0;
}

/** Budget typed by the person: "" or 0 removes it; negative, not a number or absurdly large is refused (null). */
export function parseBudget(raw: string): number | null {
  const s = raw.trim().replace(",", ".");
  if (s === "") return 0;
  const n = Number(s);
  if (!Number.isFinite(n) || n < 0 || n > 1_000_000) return null;
  return Math.round(n * 100) / 100;
}
