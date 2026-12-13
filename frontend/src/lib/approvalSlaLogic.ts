/** Pure logic of «Plazos de aprobación» (tests: approvalSlaLogic.test.mjs). Mirrors approvalsla.Effective; the server is authoritative. */

export interface SlaConfig { dept_id: string; level_hours: number; remind_hours: number }
export interface SlaView { plazos: SlaConfig[]; can_edit: boolean }
export interface SlaNode { id: string; parent_id?: string }
/** from: "" = the whole organization, "-" = nothing set, otherwise the department id that sets it. */
export interface SlaEffective { level_hours: number; remind_hours: number; level_from: string; remind_from: string }

export const ORG = "";
export const MAX_HOURS = 720;

/** The department and those above it, nearest first. */
export function chainOf(dept: string, nodes: SlaNode[]): string[] {
  const parent = new Map(nodes.map((n) => [n.id, n.parent_id ?? ""]));
  const out: string[] = []; let cur = dept;
  for (let g = 0; g < 64 && cur; g++) { out.push(cur); cur = parent.get(cur) ?? ""; }
  return out;
}

/** The plazo that applies: the strictest (smallest) of the department, the ones above it and the organization. */
export function effectiveSla(dept: string, plazos: SlaConfig[], nodes: SlaNode[]): SlaEffective {
  const by = new Map(plazos.map((c) => [c.dept_id, c]));
  const chain = [...chainOf(dept, nodes), ORG];
  let level = 0, remind = 0, lf = "-", rf = "-";
  for (const id of chain) {
    const c = by.get(id); if (!c) continue;
    if (c.level_hours > 0 && (level === 0 || c.level_hours < level)) { level = c.level_hours; lf = id; }
    if (c.remind_hours > 0 && (remind === 0 || c.remind_hours < remind)) { remind = c.remind_hours; rf = id; }
  }
  if (level > 0 && remind >= level) remind = Math.floor(level / 2); // a stricter level elsewhere: the reminder stays inside it
  return { level_hours: level, remind_hours: remind, level_from: lf, remind_from: rf };
}

/** i18n key of what is wrong with the typed plazo, or "". */
export function slaProblem(level: string, remind: string): string {
  const l = Number(level.trim() === "" ? NaN : level.trim()), r = remind.trim() === "" ? 0 : Number(remind.trim());
  if (!Number.isInteger(l) || l < 1 || l > MAX_HOURS) return "sla.err.level";
  if (!Number.isInteger(r) || r < 0 || r > MAX_HOURS) return "sla.err.remind";
  if (r > 0 && r >= l) return "sla.err.remindLate";
  return "";
}

/** Business hours as days of 8 hours, for reading. */
export function hoursToDays(h: number): number { return Math.round((h / 8) * 10) / 10; }

export function slaErrorKey(status: number): string | undefined {
  if (status === 403) return "sla.err.forbidden";
  if (status === 400) return "sla.err.invalid";
  return undefined;
}
