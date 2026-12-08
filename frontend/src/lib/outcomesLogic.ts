/** Pure logic of the results of the work (tests: outcomesLogic.test.mjs). Contract: backend/internal/api/outcomes.go and
 * backend/internal/outcomes. These are outcome measures (cycle time, resolved without intervention, exceptions, rework,
 * deadline) per department, agent and kind of work, against the baseline the leader entered. Nothing here estimates
 * time or money saved. Never per person. */

export interface OutcomeMeasures {
  cases: number; done: number; unattended: number; exceptions: number; reworked: number;
  /** fewer cases than the minimum: say "pocos casos todavía" instead of percentages */
  few: boolean;
  cycle_median_hours: number | null; cycle_p90_hours: number | null;
  unattended_pct: number | null; exception_pct: number | null; rework_pct: number | null;
  on_time_cases: number; on_time_pct: number | null;
}
export interface OutcomeTrend { cycle_pct: number | null; unattended_points: number | null; exception_points: number | null }
export interface OutcomeBaseline { baseline_hours: number; target_hours: number | null; note: string; updated_at?: string; change_pct: number | null }
export interface OutcomeGroup { id: string; name: string; measures: OutcomeMeasures; trend: OutcomeTrend | null; baseline: OutcomeBaseline | null }
export interface OutcomeDept extends OutcomeGroup { counts_only: boolean; agents: OutcomeGroup[]; kinds: OutcomeGroup[] }
export interface OutcomeReport { days: number; min_cases: number; departments: OutcomeDept[] }

export const OUTCOME_RANGES = [30, 90, 180] as const;
/** The kind of work that stands for all the work of a department (also the key of its baseline). */
export const ALL_KIND = "all";

export type TimeParts = { unit: "none" | "min" | "hours" | "days"; n: number };

/** A duration for a person: "35 min", "5,5 h", "3 días". */
export function timeParts(hours: number | null | undefined): TimeParts {
  if (hours == null || !Number.isFinite(hours) || hours < 0) return { unit: "none", n: 0 };
  if (hours < 1) return { unit: "min", n: Math.max(1, Math.round(hours * 60)) };
  if (hours < 48) return { unit: "hours", n: Math.round(hours * 10) / 10 };
  return { unit: "days", n: Math.round((hours / 24) * 10) / 10 };
}

/** What the leader typed ("3" + "days") as hours; null when it is not a time above 0 (at most a year). */
export function toHours(value: string, unit: "hours" | "days"): number | null {
  const n = Number(value.replace(",", "."));
  if (!Number.isFinite(n) || n <= 0) return null;
  const h = unit === "days" ? n * 24 : n;
  return h <= 24 * 365 ? Math.round(h * 100) / 100 : null;
}

/** The inverse, to fill the form of an existing baseline: whole days when it is a multiple of a day. */
export function fromHours(hours: number): { value: string; unit: "hours" | "days" } {
  if (hours >= 24 && Math.abs(hours / 24 - Math.round(hours / 24)) < 1e-9) return { value: String(Math.round(hours / 24)), unit: "days" };
  return { value: String(hours), unit: "hours" };
}

/** Whether a change of the cycle time is good news: negative = faster. */
export function cycleDirection(pct: number | null | undefined): "faster" | "slower" | "same" | "none" {
  if (pct == null || !Number.isFinite(pct)) return "none";
  if (Math.abs(pct) < 1) return "same";
  return pct < 0 ? "faster" : "slower";
}

/** A rate for the screen, "—" while there are too few cases. */
export function pctText(v: number | null | undefined): string {
  return v == null ? "—" : `${Math.round(v * 10) / 10} %`.replace(".", ",");
}

/** The groups worth a row: the ones with work, and the ones with a baseline. */
export function visibleGroups(gs: OutcomeGroup[]): OutcomeGroup[] {
  return gs.filter((g) => g.measures.cases > 0 || g.baseline != null);
}

export interface OutcomeCsvLabels {
  scope: string; department: string; name: string; cases: string; median: string; p90: string; unattended: string; exceptions: string;
  rework: string; onTime: string; baseline: string; change: string; scopeDept: string; scopeAgent: string; scopeKind: string; general: string; all: string;
}

const cell = (v: string | number | null | undefined): string => {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s) && typeof v !== "number") s = `'${s}`;
  return /[",\r\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

/** One row per department, agent and kind of work. Rates and times are left empty while there are few cases. No people. */
export function outcomesCsv(depts: OutcomeDept[], l: OutcomeCsvLabels, general: (d: OutcomeDept) => boolean = () => false): string {
  const rows = [[l.scope, l.department, l.name, l.cases, l.median, l.p90, l.unattended, l.exceptions, l.rework, l.onTime, l.baseline, l.change].map(cell).join(",")];
  const add = (scope: string, dept: string, g: OutcomeGroup, name: string) => {
    const m = g.measures;
    rows.push([scope, dept, name, m.cases, m.cycle_median_hours, m.cycle_p90_hours, m.unattended_pct, m.exception_pct, m.rework_pct, m.on_time_pct,
      g.baseline?.baseline_hours ?? null, g.baseline?.change_pct ?? null].map(cell).join(","));
  };
  for (const d of depts) {
    const dn = general(d) ? l.general : d.name;
    add(l.scopeDept, dn, d, dn);
    for (const a of d.agents) add(l.scopeAgent, dn, a, a.name);
    for (const k of d.kinds) add(l.scopeKind, dn, k, k.id === ALL_KIND ? l.all : k.name);
  }
  return rows.join("\r\n") + "\r\n";
}
