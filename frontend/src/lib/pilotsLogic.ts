/** Pure rules of the pilot screens (tested in pilotsLogic.test.mjs). Contract: backend/internal/pilots and internal/api/pilots.go. */

export type PilotMetric = "cases" | "unattended_pct" | "exception_pct" | "rework_pct" | "cycle_median_hours" | "on_time_pct" | "active_people" | "spend_usd" | "manual";
export const PILOT_METRICS: PilotMetric[] = ["cases", "unattended_pct", "exception_pct", "rework_pct", "cycle_median_hours", "on_time_pct", "active_people", "spend_usd", "manual"];
const PCT: PilotMetric[] = ["unattended_pct", "exception_pct", "rework_pct", "on_time_pct"];
const LOWER_IS_BETTER: PilotMetric[] = ["exception_pct", "rework_pct", "cycle_median_hours", "spend_usd"];

export interface CriterionDraft { name: string; metric: PilotMetric; direction: "gte" | "lte"; target: string }
export interface PilotDraft {
  name: string; sponsor_id: string; start_date: string; decision_date: string; budget_usd: string;
  offices: string[]; participants: string[]; criteria: CriterionDraft[]; data_handling: string;
}

export const emptyCriterion = (): CriterionDraft => ({ name: "", metric: "cases", direction: "gte", target: "" });
export const emptyPilot = (): PilotDraft => ({ name: "", sponsor_id: "", start_date: "", decision_date: "", budget_usd: "", offices: [], participants: [], criteria: [emptyCriterion()], data_handling: "keep_per_contract" });

/** The measure that is read as a percentage. */
export const isPct = (m: string): boolean => PCT.includes(m as PilotMetric);
/** Which way a measure improves (a manual criterion lets the person choose). */
export function defaultDirection(m: PilotMetric): "gte" | "lte" { return LOWER_IS_BETTER.includes(m) ? "lte" : "gte"; }

const daysBetween = (a: string, b: string): number => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400000);

/** What is missing or wrong before the pilot can be created: the i18n key of the first problem, "" when it can go. */
export function pilotProblem(d: PilotDraft, today: string): string {
  if (d.name.trim().length < 3) return "pilot.err.name";
  if (!d.sponsor_id) return "pilot.err.sponsor";
  if (!d.start_date || !d.decision_date) return "pilot.err.dates";
  if (d.start_date < today) return "pilot.err.startPast";
  if (d.decision_date <= today) return "pilot.err.decisionPast";
  if (d.decision_date <= d.start_date) return "pilot.err.order";
  const span = daysBetween(d.start_date, d.decision_date);
  if (span < 7) return "pilot.err.tooShort";
  if (span > 120) return "pilot.err.tooLong";
  if (d.offices.length === 0) return "pilot.err.offices";
  if (d.participants.length === 0) return "pilot.err.people";
  if (d.budget_usd.trim() !== "" && !(Number(d.budget_usd) >= 0)) return "pilot.err.budget";
  if (d.criteria.length === 0 || d.criteria.length > 8) return "pilot.err.criteria";
  for (const c of d.criteria) {
    if (c.name.trim().length < 2) return "pilot.err.criterionName";
    if (!(Number(c.target) > 0)) return "pilot.err.target";
    if (isPct(c.metric) && Number(c.target) > 100) return "pilot.err.pct";
  }
  return "";
}

/** What the criteria say in one line: «Casos terminados: al menos 40». The unit is appended by the screen. */
export function targetText(c: { metric: string; direction: string; target: number }, atLeast: string, atMost: string): string {
  const unit = isPct(c.metric) ? "%" : c.metric === "spend_usd" ? " USD" : c.metric === "cycle_median_hours" ? " h" : "";
  return `${c.direction === "lte" ? atMost : atLeast} ${c.target}${unit}`;
}

export type Status = "met" | "not_met" | "no_data";
/** Colour class of a criterion: nothing is shown as met while there is no data. */
export function statusTone(s: string): string { return s === "met" ? "text-ok" : s === "not_met" ? "text-err" : "text-mute"; }

/** How far a value is toward its target, 0..100 (for the bar). Lower-is-better measures count down from twice the target. */
export function progressPct(value: number | null | undefined, c: { direction: string; target: number }): number {
  if (value === null || value === undefined || !(c.target > 0)) return 0;
  const p = c.direction === "lte" ? (value <= c.target ? 100 : Math.max(0, 100 - ((value - c.target) / c.target) * 100)) : (value / c.target) * 100;
  return Math.max(0, Math.min(100, Math.round(p)));
}

/** i18n key of the sentence for the days left ("Faltan 12 días", "Hoy se decide", "Pasó hace 3 días"). */
export function daysKey(left: number): { key: string; n: number } {
  if (left < 0) return { key: "pilot.days.over", n: -left };
  if (left === 0) return { key: "pilot.days.today", n: 0 };
  return { key: left === 1 ? "pilot.days.one" : "pilot.days.left", n: left };
}

/** Whether the pilot needs the sponsor's attention: open and 14 days or less from the decision (or past it). */
export function needsDecision(p: { status: string; days_left: number }): boolean { return p.status === "open" && p.days_left <= 14; }

/** The decisions the person may take, in the order of the screen; converting is finance's. */
export function decisionsFor(c: { can_decide: boolean; can_convert: boolean; extensions: number }): string[] {
  const out: string[] = [];
  if (c.can_decide && c.extensions < 2) out.push("extend");
  if (c.can_convert) out.push("convert");
  if (c.can_decide) out.push("end");
  return out;
}

/** The new date of an extension must be after the current one and not past 120 days from it. */
export function extendProblem(current: string, next: string, today: string): string {
  if (!next) return "pilot.err.dates";
  if (next <= current || next <= today) return "pilot.err.extendDate";
  if (daysBetween(current, next) > 120) return "pilot.err.tooLong";
  return "";
}

/** i18n key of what was done with the data when the pilot ended. */
export function endKey(d: { held: boolean; error?: string; already_pending: boolean; scheduled: boolean }): string {
  if (d.held) return "pilot.end.doneHeld";
  if (d.error) return "pilot.end.doneManual";
  if (d.already_pending) return "pilot.end.donePending";
  return d.scheduled ? "pilot.end.doneScheduled" : "pilot.end.doneNone";
}

/** The data handlings in the order of the screen: keeping is first and the default; the other two delete. */
export const DATA_HANDLINGS = ["keep_per_contract", "export_then_delete", "delete"] as const;
export const deletesData = (h: string): boolean => h === "delete" || h === "export_then_delete";

/** Ending a pilot with deletion: the owner types the name of the company, and nothing may block it (the server checks both). */
export function endProblem(plan: { deletes: boolean; blockers: string[] } | null, typed: string): string {
  if (!plan || !plan.deletes) return "";
  if (plan.blockers.length > 0) return "pilot.end.blockedIntro";
  if (typed.trim() === "") return "pilot.end.typeName";
  return "";
}
