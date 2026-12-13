/** Pure logic of «Despliegue por oleadas» (tests: rolloutLogic.test.mjs). Contract: backend/internal/api/rollout.go. The server decides everything; this presents. */

export interface Criteria { observe_days: number; min_adoption_pct: number; max_rejection_pct: number; max_incidents: number | null; max_cost_per_person: number }
export interface CriterionResult { key: string; target: number; actual: number; met: boolean }
export interface Readiness { dept_id: string; item: string; done: boolean; note?: string; by?: string; at?: string }
export interface RoDept { dept_id: string; name: string; checklist: Readiness[]; ready: boolean }
export interface RoMetrics { people: number; active_people: number; requests: number; approvals_decided: number; rejected: number; incidents: number; cost: number }
export interface RoWave {
  id: string; seq: number; name: string; status: "planned" | "active" | "completed"; planned_start?: string; criteria: Criteria;
  started_at?: string; started_by?: string; completed_at?: string; departments: RoDept[]; metrics?: RoMetrics; results?: CriterionResult[]; can_start: boolean;
}
export interface RoDecision { id: string; wave_id: string; kind: "start" | "go" | "no_go"; reason?: string; override?: boolean; results?: CriterionResult[]; actor: string; at: string }
export interface RoOverview { waves: RoWave[]; decisions: RoDecision[]; enabled: boolean; items: string[] }
export interface RoView { rollout: RoOverview; can_plan: boolean; can_confirm_connectors: boolean }
export interface RoWaveForm { name: string; planned_start: string; observe_days: string; min_adoption_pct: string; max_rejection_pct: string; max_incidents: string; max_cost_per_person: string }

export const MIN_REASON = 10; // backend/internal/rollout: MinOverrideReason
export const ITEM_ORDER = ["leader_named", "rules_set", "training_done", "connectors_approved"] as const;
/** The items a person can confirm by hand (the leader is verified from the org chart, never attested). */
export const MANUAL_ITEMS = ["rules_set", "training_done", "connectors_approved"] as const;

export const EMPTY_WAVE_FORM: RoWaveForm = { name: "", planned_start: "", observe_days: "14", min_adoption_pct: "", max_rejection_pct: "", max_incidents: "", max_cost_per_person: "" };

const num = (s: string): number | null => { const t = s.trim().replace(",", "."); if (t === "") return 0; const n = Number(t); return Number.isFinite(n) ? n : null; };

/** i18n key of what is wrong with the form, or "" when it can be sent. */
export function waveFormProblem(f: RoWaveForm): string {
  if (f.name.trim().length < 2) return "ro.err.name";
  const d = num(f.observe_days);
  if (d === null || !Number.isInteger(d) || d < 0 || d > 365) return "ro.err.days";
  for (const s of [f.min_adoption_pct, f.max_rejection_pct]) { const p = num(s); if (p === null || p < 0 || p > 100) return "ro.err.pct"; }
  if (f.max_incidents.trim() !== "") { const i = num(f.max_incidents); if (i === null || !Number.isInteger(i) || i < 0) return "ro.err.incidents"; }
  const c = num(f.max_cost_per_person); if (c === null || c < 0) return "ro.err.cost";
  if (f.planned_start && !/^\d{4}-\d{2}-\d{2}$/.test(f.planned_start)) return "ro.err.date";
  return "";
}

export function waveBody(f: RoWaveForm) {
  return {
    name: f.name.trim(), planned_start: f.planned_start,
    criteria: {
      observe_days: num(f.observe_days) ?? 0, min_adoption_pct: num(f.min_adoption_pct) ?? 0, max_rejection_pct: num(f.max_rejection_pct) ?? 0,
      max_incidents: f.max_incidents.trim() === "" ? null : (num(f.max_incidents) ?? 0), max_cost_per_person: num(f.max_cost_per_person) ?? 0,
    } satisfies Criteria,
  };
}

export function formOfWave(w: RoWave): RoWaveForm {
  const c = w.criteria;
  const s = (n: number) => (n ? String(n) : "");
  return { name: w.name, planned_start: w.planned_start ?? "", observe_days: String(c.observe_days || 14), min_adoption_pct: s(c.min_adoption_pct), max_rejection_pct: s(c.max_rejection_pct), max_incidents: c.max_incidents == null ? "" : String(c.max_incidents), max_cost_per_person: s(c.max_cost_per_person) };
}

/** Which criteria are switched on (a zero, or none for incidents, switches it off). */
export function activeCriteria(c: Criteria): string[] {
  const out: string[] = [];
  if (c.min_adoption_pct > 0) out.push("adoption");
  if (c.max_rejection_pct > 0) out.push("quality");
  if (c.max_incidents != null) out.push("incidents");
  if (c.max_cost_per_person > 0) out.push("cost");
  return out;
}

/** Criteria met / measured, for the progress bar. */
export function criteriaProgress(results: CriterionResult[] | undefined): { met: number; total: number; pct: number } {
  const total = results?.length ?? 0, met = (results ?? []).filter((r) => r.met).length;
  return { met, total, pct: total === 0 ? 0 : Math.round((met / total) * 100) };
}

/** Days still to wait before the decision (0 once the observation period is over; null when the wave is not running). */
export function observeDaysLeft(w: RoWave, now: number): number | null {
  if (w.status !== "active" || !w.started_at) return null;
  const end = Date.parse(w.started_at) + (w.criteria.observe_days > 0 ? w.criteria.observe_days : 14) * 86400000;
  return Math.max(0, Math.ceil((end - now) / 86400000));
}

/** Checklist items of a department in the fixed order; an item nobody confirmed is shown as pending. */
export function checklistRows(d: RoDept): { item: string; done: boolean; note: string; by: string }[] {
  return ITEM_ORDER.map((item) => { const r = d.checklist?.find((c) => c.item === item); return { item, done: !!r?.done, note: r?.note ?? "", by: r?.by ?? "" }; });
}

export function readyCount(w: RoWave): { ready: number; total: number } {
  return { ready: w.departments.filter((d) => d.ready).length, total: w.departments.length };
}

export function reasonProblem(reason: string): string { return reason.trim().length < MIN_REASON ? "ro.err.reason" : ""; }

/** Whether the go / no-go can be taken now: the wave runs and the observation period is over (the server checks again). */
export function canDecide(w: RoWave, now: number): boolean { return w.status === "active" && observeDaysLeft(w, now) === 0; }

export interface TreeOffice { id: string; name: string; parent_id?: string; general?: boolean }

/** The offices in tree order (a parent before its children) with the indentation level. The General office is not a department of the rollout. */
export function treeOrder(offices: TreeOffice[]): (TreeOffice & { level: number })[] {
  const list = offices.filter((o) => !o.general);
  const ids = new Set(list.map((o) => o.id));
  const kids = new Map<string, TreeOffice[]>();
  for (const o of list) { const p = o.parent_id && ids.has(o.parent_id) ? o.parent_id : ""; kids.set(p, [...(kids.get(p) ?? []), o]); }
  const out: (TreeOffice & { level: number })[] = [];
  const seen = new Set<string>();
  const walk = (p: string, level: number) => {
    for (const o of (kids.get(p) ?? []).slice().sort((a, b) => a.name.localeCompare(b.name))) {
      if (seen.has(o.id)) continue;
      seen.add(o.id); out.push({ ...o, level }); walk(o.id, level + 1);
    }
  };
  walk("", 0);
  return out;
}

/** wave id each department is in. */
export function waveOfDepartment(waves: RoWave[]): Map<string, string> {
  const m = new Map<string, string>();
  for (const w of waves) for (const d of w.departments) m.set(d.dept_id, w.id);
  return m;
}

/** Departments with no wave yet, in tree order. */
export function unassigned(offices: TreeOffice[], waves: RoWave[]) {
  const of = waveOfDepartment(waves);
  return treeOrder(offices).filter((o) => !of.has(o.id));
}

/** A department can be moved only while its wave has not started. */
export function canMoveDepartment(w: RoWave | undefined): boolean { return !w || w.status === "planned"; }

export type RoAction = "plan" | "assign" | "readiness" | "start" | "decide";

/**
 * The sentence key for a refusal. The server's own text is technical and never shown; its code and status pick the phrase.
 * Whoever started a wave cannot also decide it (separation of duties): said plainly.
 */
export function rolloutErrorKey(status: number, code: string | undefined, action: RoAction): string | undefined {
  if (code === "criteria_not_met") return "ro.err.criteria";
  if (action === "decide" && status === 403) return "ro.err.separation";
  if (action === "decide" && status === 409) return "ro.err.observing";
  if (action === "start" && status === 409) return "ro.err.start";
  if (action === "assign" && status === 409) return "ro.err.started";
  if (status === 403) return action === "readiness" ? "ro.err.readiness403" : "ro.err.forbidden";
  return undefined;
}

/** The unit key of a criterion value. */
export function criterionUnit(key: string): "ro.val.pct" | "ro.val.cost" | "ro.val.count" {
  return key === "adoption" || key === "quality" ? "ro.val.pct" : key === "cost" ? "ro.val.cost" : "ro.val.count";
}

export const round2 = (v: number) => Math.round(v * 100) / 100;
