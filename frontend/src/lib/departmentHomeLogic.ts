/** The home of a department (`/departamento`): who sees it, which branch it opens on, its tabs, its four figures and the
 *  timeline of activity. Pure: tests in departmentHomeLogic.test.mjs. The server still decides everything; this only decides
 *  what to draw. Offices come from GET /offices (backend/internal/api/offices.go). */

export interface DeptOffice {
  id: string; name: string; general: boolean; parent_id?: string; can_manage: boolean; can_enter: boolean;
  member_count: number; agents: string[]; child_count?: number;
}
export interface DeptViewer { admin: boolean }

export const DEPT_TABS = ["summary", "calendar", "work", "people", "agents", "folders", "rules", "budget", "subs", "activity", "start"] as const;
/** The tabs only a finance or procurement department gets (purchase to pay): the matrix of authority, purchases and expenses. */
export const FINANCE_TABS = ["authority", "purchases", "expenses"] as const;
/** The tabs of Operations and IT departments (by name): frontline, procedures and counts; the IT window, access and changes. */
export const OPSIT_TABS = ["ops", "it"] as const;
export type DeptTab = (typeof DEPT_TABS)[number] | (typeof FINANCE_TABS)[number] | (typeof OPSIT_TABS)[number];

const ALIAS: Record<string, DeptTab> = {
  resumen: "summary", personas: "people", agentes: "agents", carpetas: "folders", archivos: "folders",
  autoridad: "authority", matriz: "authority", compras: "purchases", pagos: "purchases", gastos: "expenses", viaticos: "expenses",
  reglas: "rules", aprobaciones: "rules", presupuesto: "budget", subdepartamentos: "subs", actividad: "activity", calendario: "calendar", ciclos: "calendar", trabajo: "work",
  arranque: "start", "primera-semana": "start",
};

/** Departments of finance and procurement (by name, in the words companies use): they get the purchase-to-pay tabs. */
const FINANCE_WORDS = [
  "finanz", "contab", "compras", "adquisici", "tesorer", "cuentas por pagar", "cxp", "proveedor", "abastec", "procure", "purchas", "financ",
  "accounting", "accounts pay", "treasur", "payable", "tax", "fiscal", "impuesto", "contrat", "suprimentos", "contas", "compra",
];
const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
export const isFinanceDept = (name: string): boolean => { const n = fold(name || ""); return FINANCE_WORDS.some((w) => n.includes(w)); };


/** Departments whose «Mi departamento» gets the Operations tab / the IT tab. By name, like Legal and RR. HH. */
const OPS = /(^|\s)(operaci[oó]n(es)?|opera[cç][oõ]es|operations|log[ií]stica|logistics|log[ií]stic[ao]|almac[eé]n|armaz[eé]m|warehouse|manufactura|manufacturing|producci[oó]n|produ[cç][aã]o|production|mantenimiento|manuten[cç][aã]o|maintenance|cadena de suministro|supply chain|comercio exterior|aduana)(\s|$|[›>])/i;
const IT = /(^|\s)(ti|it|tecnolog[ií]a|tecnologia|sistemas|inform[aá]tica|infraestructura|infrastructure|mesa de ayuda|help ?desk|service ?desk|tecnologia da informa[cç][aã]o)(\s|$|[›>])/i;

export const isOperationsOffice = (name: string): boolean => OPS.test(name.trim());
export const isItOffice = (name: string): boolean => IT.test(name.trim());

/** `?tab=` of the address: names in Spanish or English; anything else opens the summary. */
export function resolveDeptTab(raw: string | null | undefined): DeptTab {
  const k = String(raw ?? "").trim().toLowerCase();
  if ((DEPT_TABS as readonly string[]).includes(k) || (FINANCE_TABS as readonly string[]).includes(k) || (OPSIT_TABS as readonly string[]).includes(k)) return k as DeptTab;
  return ALIAS[k] ?? "summary";
}

/** The tabs a person sees: a leader of the department sees all ten; somebody who only enters it (not its leader) does not
 *  get the ones that change rules, money or the tree. */
export function visibleTabs(o: Pick<DeptOffice, "can_manage"> & { name?: string; general?: boolean; champion?: boolean }, v: DeptViewer): DeptTab[] {
  // «Arranque» (first week of the team, practice data, success criteria, champions) belongs to a department, never to General
  const all: DeptTab[] = o.general ? DEPT_TABS.filter((k) => k !== "start") : [...DEPT_TABS];
  const opsit: DeptTab[] = o.general ? [] : [...(isOperationsOffice(o.name ?? "") ? ["ops" as const] : []), ...(isItOffice(o.name ?? "") ? ["it" as const] : [])];
  if (o.can_manage || v.admin) return [...all, ...(!o.general && isFinanceDept(o.name ?? "") ? FINANCE_TABS : []), ...opsit];
  // a champion who does not manage the department gets only their own screen: «Arranque» with the champion board
  if (o.champion && !o.general) return ["start"];
  return all.filter((k) => k !== "rules" && k !== "budget" && k !== "subs" && k !== "calendar" && k !== "start");
}

/** The tab to draw: the asked one when it is visible, else the summary. */
export const tabOrSummary = (tab: DeptTab, visible: DeptTab[]): DeptTab => (visible.includes(tab) ? tab : "summary");

/** Only office leaders and the direction see the page; an employee gets a plain message. */
export function canSeeDepartmentHome(offices: DeptOffice[], v: DeptViewer): boolean {
  return v.admin || offices.some((o) => o.can_manage && o.can_enter);
}

/** The offices the person manages (leader or direction), General first. */
export function managedOffices<O extends DeptOffice>(offices: O[], v: DeptViewer): O[] {
  const mine = offices.filter((o) => o.can_enter && (o.can_manage || v.admin));
  return [...mine].sort((a, b) => (a.general === b.general ? a.name.localeCompare(b.name) : a.general ? -1 : 1));
}

/** The tops of the branches a person manages: managed offices whose parent is not managed too. A leader of several branches
 *  has several; the direction (who manages General) has one. */
export function branchRoots<O extends DeptOffice>(managed: O[]): O[] {
  const ids = new Set(managed.map((o) => o.id));
  return managed.filter((o) => !o.parent_id || o.parent_id === o.id || !ids.has(o.parent_id));
}

/** The office `/departamento` opens on: the first branch of the person. */
export const defaultOffice = <O extends DeptOffice>(managed: O[]): O | undefined => branchRoots(managed)[0];

const byId = <O extends DeptOffice>(offices: O[]) => new Map(offices.map((o) => [o.id, o]));

/** The offices from the top down to `id` (General first when it is above), cutting a loop in the data. */
export function chainTo<O extends DeptOffice>(offices: O[], id: string): O[] {
  const map = byId(offices);
  const out: O[] = [];
  const seen = new Set<string>();
  let cur = map.get(id);
  while (cur && !seen.has(cur.id)) {
    seen.add(cur.id);
    out.unshift(cur);
    cur = cur.parent_id ? map.get(cur.parent_id) : undefined;
  }
  return out;
}

/** The department and everything under it (itself first), each once. */
export function branchOf<O extends DeptOffice>(offices: O[], id: string): O[] {
  const map = byId(offices);
  const root = map.get(id);
  if (!root) return [];
  const out: O[] = [];
  const seen = new Set<string>();
  const walk = (o: O) => {
    if (seen.has(o.id)) return;
    seen.add(o.id); out.push(o);
    offices.filter((c) => c.parent_id === o.id && !c.general).sort((a, b) => a.name.localeCompare(b.name)).forEach(walk);
  };
  walk(root);
  return out;
}

/** The departments hanging directly from `id`. */
export const childrenOf = <O extends DeptOffice>(offices: O[], id: string): O[] => offices.filter((o) => o.parent_id === id && !o.general && o.id !== id);

/** The rows the branch tree draws (components/direction/DirectionTree) for the leader's branch: the same shape the direction
 *  panel gets, built from what a leader may read. People and agents are those of each office; the server decides the rest. */
export function treeRows<O extends DeptOffice & { visibility?: "open" | "private"; leads?: { user_id: string; name: string }[]; folder_path?: string }>(branch: O[], rootId: string) {
  const ids = new Set(branch.map((o) => o.id));
  return branch.map((o) => ({
    id: o.id, name: o.name, general: o.general, visibility: (o.visibility ?? "open") as "open" | "private",
    leads: o.leads ?? [], people: o.member_count, agents: o.agents.length, work_in_progress: 0, pending_approvals: 0,
    oldest_pending_at: null as string | null, spent_month_usd: 0, certified: null as number | null, folder_path: o.folder_path ?? "",
    needs_attention: false,
    parent_id: o.id === rootId ? "" : o.parent_id && ids.has(o.parent_id) ? o.parent_id : "",
    children: branch.filter((c) => c.parent_id === o.id && !c.general).map((c) => c.id),
  }));
}

/* ---------- the four figures of the summary ---------- */

export interface Awaiting { id: string; office_id?: string; status?: string; created_at: string; high_risk?: boolean; can_decide?: boolean }
const GENERAL = "general";
const officeIdOf = (x?: string) => (!x || x === GENERAL ? GENERAL : x);

/** What waits for this person in the branch: pending approvals whose office is in it (no office = General), oldest first. */
export function awaitingOf<T extends Awaiting>(items: T[], branchIds: ReadonlySet<string>): T[] {
  return items.filter((a) => (a.status ?? "pending") === "pending" && branchIds.has(officeIdOf(a.office_id)))
    .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
}

const DAY = 24 * 3600_000;

/** «Trabajo revisado a tiempo»: the share of what waits that has waited less than a day. Nothing waiting is 100 %. */
export function reviewedOnTimePct(pending: { created_at: string }[], now: number): number {
  if (pending.length === 0) return 100;
  const fresh = pending.filter((a) => { const t = Date.parse(a.created_at); return !Number.isFinite(t) || now - t < DAY; }).length;
  return Math.round((fresh / pending.length) * 100);
}

/** «Pedidos esta semana»: conversations started in the last seven days. */
export function requestsThisWeek(rows: { created_at: string }[], now: number): number {
  return rows.filter((r) => { const t = Date.parse(r.created_at); return Number.isFinite(t) && now - t >= 0 && now - t < 7 * DAY; }).length;
}

/** The monthly budget as a figure: the percentage used, or null when the department has no cap. */
export function budgetFigure(d: { limit_usd: number; used_pct: number; status?: string } | undefined | null): number | null {
  if (!d || d.limit_usd <= 0 || d.status === "no_limit") return null;
  return Math.max(0, Math.round(d.used_pct));
}

/** Agents working now: those of the department with a task that is running (or thinking/working in the office). */
export function workingNow(agentIds: string[], states: Record<string, string | undefined>): number {
  const busy = new Set(["working", "thinking", "talking", "reviewing"]);
  return agentIds.filter((id) => busy.has(states[id] ?? "")).length;
}

/* ---------- activity ---------- */

export interface ActivityRow { request_id: string; title: string; status: string; office_name?: string; asked_by?: string; created_at: string }
export interface ActivityFilter { person: string; agent: string; from: string; to: string; text: string }
export const NO_FILTER: ActivityFilter = { person: "", agent: "", from: "", to: "", text: "" };

/** The sessions of the branch: the server already limits them to what the person may read; with several branches the ids
 *  of the offices of this one keep the others out (no office is General). A row without the field is kept. */
export function inBranch<R extends { office_id?: string }>(rows: R[], ids: ReadonlySet<string>): R[] {
  if (ids.size === 0) return rows;
  return rows.filter((r) => r.office_id === undefined || ids.has(officeIdOf(r.office_id)));
}

/** The people who asked for something, once each, in order. */
export const peopleOf = (rows: { asked_by?: string }[]): string[] => [...new Set(rows.map((r) => r.asked_by ?? "").filter(Boolean))].sort((a, b) => a.localeCompare(b));

/** Filters the timeline (newest first). `agentIds` is the set of request ids whose agent matches, when an agent was picked
 *  (null while it is not known: nothing is hidden then). Dates are `YYYY-MM-DD`, inclusive, in the viewer's day. */
export function filterActivity<R extends ActivityRow>(rows: R[], f: ActivityFilter, agentIds: ReadonlySet<string> | null = null): R[] {
  const from = f.from ? new Date(`${f.from}T00:00:00`).getTime() : -Infinity;
  const to = f.to ? new Date(`${f.to}T23:59:59.999`).getTime() : Infinity;
  const q = f.text.trim().toLowerCase();
  return rows
    .filter((r) => {
      const at = Date.parse(r.created_at);
      if (Number.isFinite(at) && (at < from || at > to)) return false;
      if (f.person && r.asked_by !== f.person) return false;
      if (f.agent && agentIds && !agentIds.has(r.request_id)) return false;
      if (q && !`${r.title} ${r.asked_by ?? ""}`.toLowerCase().includes(q)) return false;
      return true;
    })
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

/** Rows of the timeline grouped by day (the key is the local `YYYY-MM-DD`), newest day first. */
export function byDay<R extends { created_at: string }>(rows: R[]): { day: string; rows: R[] }[] {
  const out = new Map<string, R[]>();
  for (const r of rows) {
    const d = new Date(r.created_at);
    const key = Number.isNaN(d.getTime()) ? "" : `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    out.set(key, [...(out.get(key) ?? []), r]);
  }
  return [...out].map(([day, rows]) => ({ day, rows })).sort((a, b) => b.day.localeCompare(a.day));
}

const csvCell = (v: string) => (/[",\n\r]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
/** The filtered timeline as a CSV (what the person sees, no more). A cell that would run as a formula in a spreadsheet is defused. */
export function activityCsv(rows: ActivityRow[], head: string[]): string {
  const safe = (v: string) => (/^[=+\-@\t\r]/.test(v) ? `'${v}` : v);
  const lines = [head.map(csvCell).join(",")];
  for (const r of rows) lines.push([r.created_at, r.title, r.asked_by ?? "", r.office_name ?? "", r.status].map((x) => csvCell(safe(String(x)))).join(","));
  return lines.join("\n");
}

/** The word for the state of a request in the timeline (the screen says it in plain language). */
export function activityStatus(s: string): "done" | "failed" | "cancelled" | "waiting" | "running" {
  if (s === "done") return "done";
  if (s === "failed") return "failed";
  if (s === "cancelled") return "cancelled";
  if (s === "awaiting_approval" || s === "awaiting_confirmation" || s === "paused") return "waiting";
  return "running";
}

/** Did this agent take part in the conversation? Steps and the deliverable name agents by their name; compared without case. */
export function agentTookPart(trace: { steps: { agent?: string; from_agent?: string }[]; deliverable?: { agent: string } }, agentName: string): boolean {
  const n = agentName.trim().toLowerCase();
  if (!n) return false;
  const is = (x?: string) => (x ?? "").trim().toLowerCase() === n;
  return trace.steps.some((s) => is(s.agent) || is(s.from_agent)) || is(trace.deliverable?.agent);
}
