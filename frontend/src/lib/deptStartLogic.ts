/** «Tu primera semana», practice mode, success criteria and the champion board (backend/internal/api/dept_start.go). Pure:
 *  tests in deptStartLogic.test.mjs. The server decides who sees what; this only decides what to draw. */

export interface FirstWeekWin {
  id: string; n: string; title: string; in: string; out: string; academy: string; reviewer: string;
  done: boolean; done_at?: string; files: { name: string; path: string }[]; prompt: string;
}
export interface PracticeState { on: boolean; path: string; files: number }
export interface FirstWeekDept {
  office_id: string; name: string; profession: string; available: boolean; reason?: string; message?: string; lesson?: string;
  practice?: PracticeState; wins: FirstWeekWin[]; done_count: number; total: number;
}
export interface TeamMember { user_id: string; name: string; done: string[]; count: number }
export interface TeamProgress {
  office_id: string; name: string; profession: string; available: boolean; reason?: string; message?: string;
  members: TeamMember[]; steps: { id: string; title: string; done: number }[]; finished?: number; total?: number;
}
export interface SuccessCriterion {
  id: string; name: string; hint: string; metric: string; direction: "gte" | "lte"; target: number; default_target: number; unit: string;
  enabled: boolean; manual: boolean; value: number | null; status: "met" | "not_met" | "no_data"; few?: boolean;
}
export interface SuccessView { office_id: string; profession: string; window_days: number; can_edit: boolean; criteria: SuccessCriterion[] }
export interface SuccessDefaults { departments: { office_id: string; name: string; profession: string; criteria: { id: string; name: string; metric: string; direction: "gte" | "lte"; target: number }[] }[] }
export interface ChampionPeople { office_id: string; can_edit: boolean; people: { user_id: string; name: string; champion: boolean }[] }
export interface BoardRequest { id: string; title: string; uses: number; days_old: number }
export interface ChampionBoard {
  office_id: string; name: string; people: number; active_people: number; adoption_known?: boolean; week_one_started: number; week_one_finished: number;
  top_requests: BoardRequest[]; proposals: BoardRequest[]; retire: BoardRequest[]; champions: string[];
}

/** The departments whose first week is worth drawing: only those the server says are available, plus a plain notice for the
 *  ones waiting for their wave (never their steps). A department with nothing left to do is collapsed. */
export function visibleDepts(list: FirstWeekDept[]): FirstWeekDept[] {
  return list.filter((d) => d.available ? d.wins.length > 0 : d.reason === "not_in_wave");
}

/** The first step still to do, so the card opens on it. */
export const nextWin = (d: FirstWeekDept): FirstWeekWin | undefined => d.wins.find((w) => !w.done);
export const allDone = (d: FirstWeekDept): boolean => d.available && d.wins.length > 0 && d.wins.every((w) => w.done);
/** 0..100. */
export const progressPct = (done: number, total: number): number => (total > 0 ? Math.max(0, Math.min(100, Math.round((done / total) * 100))) : 0);

/** Where the lesson of a step lives in the academy («empleado/modulo/unidad» -> /capacitacion/...). */
export function academyHref(unit: string): string {
  const p = unit.split("/").filter(Boolean);
  return p.length === 3 ? `/capacitacion/${p.map(encodeURIComponent).join("/")}` : "/capacitacion";
}

/** The unit kinds the server sends (`pct`, `hours`, `days`, `count`, `people`) and their i18n key. */
export const unitKey = (u: string): string => `ds.unit.${["pct", "hours", "days", "count", "people"].includes(u) ? u : "count"}`;

/** Value with its unit ("4,5 horas", "70 %"); no data is a dash, never a zero. */
export function valueText(c: Pick<SuccessCriterion, "value" | "unit">, unitLabel: string, nf: (n: number) => string = (n) => String(Math.round(n * 10) / 10)): string {
  if (c.value == null) return "—";
  return c.unit === "pct" ? `${nf(c.value)} %` : `${nf(c.value)} ${unitLabel}`.trim();
}

export type StatusTone = "ok" | "warn" | "none";
export const statusTone = (s: SuccessCriterion["status"]): StatusTone => (s === "met" ? "ok" : s === "not_met" ? "warn" : "none");

/** Pilot criteria drafted from a department type's defaults (the pilot form lets the person edit them). */
export function criteriaToDraft(defs: SuccessDefaults, offices: string[]): { name: string; metric: string; direction: "gte" | "lte"; target: string }[] {
  const out: { name: string; metric: string; direction: "gte" | "lte"; target: string }[] = [];
  const seen = new Set<string>();
  for (const d of defs.departments) {
    if (!offices.includes(d.office_id)) continue;
    for (const c of d.criteria) {
      const k = `${c.metric}|${c.name}`;
      if (seen.has(k)) continue;
      seen.add(k);
      out.push({ name: c.name, metric: c.metric, direction: c.direction, target: String(c.target) });
    }
  }
  return out.slice(0, 8);
}

/** The retire suggestion reads in plain words: «sin uso desde hace N días». */
export const retireDays = (r: BoardRequest): number => Math.max(0, r.days_old);
