/**
 * «Modelo de IA»: which models the accounts of each department may use. Pure rules of the screen; contract:
 * backend/internal/api/modelpolicy.go and application/modelaccess_admin.go. The server decides and enforces; a rule goes down
 * the department tree and a model must satisfy every rule of the branch.
 */
import type { AccessRule, DeptCap, ModelChoice, RoutingView } from "./modelRoutingLogic"; // types only: no import at run time

export interface DeptRow {
  id: string;
  name: string;
  depth: number;
  general: boolean;
  /** the rule set on this department; null = none of its own */
  own: AccessRule | null;
  /** the name of the department above whose rule applies here ("" = none above) */
  inheritedFrom: string;
  /** the models its accounts can use today */
  available: string[];
}

const ownRule = (d: DeptCap): AccessRule | null => (!d.access || d.access.mode === "all" ? null : d.access);

/** Departments in tree order (each right under the one above), the accounts without a department first. */
export function deptRows(v: RoutingView): DeptRow[] {
  const byId = new Map(v.departments.map((d) => [d.office_id, d]));
  const row = (d: DeptCap, depth: number, general: boolean): DeptRow => ({
    id: d.office_id, name: d.name, depth, general, own: ownRule(d),
    inheritedFrom: d.access_from && d.access_from !== d.office_id ? byId.get(d.access_from)?.name ?? "" : "", available: d.available_models ?? [],
  });
  const out: DeptRow[] = v.general ? [row(v.general, 0, true)] : [];
  const seen = new Set<string>();
  const walk = (parent: string, depth: number) => {
    for (const d of v.departments) {
      if ((byId.has(d.parent_id) ? d.parent_id : "") !== parent || seen.has(d.office_id)) continue;
      seen.add(d.office_id);
      out.push(row(d, depth, false));
      walk(d.office_id, depth + 1);
    }
  };
  walk("", 0);
  return out;
}

function meets(r: AccessRule | null, m: ModelChoice): boolean {
  if (!r) return true;
  if (r.mode === "local") return m.local;
  if (r.mode === "list") return (r.models ?? []).some((x) => x === m.id || x === `${m.provider}/*`);
  return false; // a rule this screen does not know allows nothing
}

/** The models a department can choose from: what the departments above it allow (its own rule does not count). */
export function selectableModels(v: RoutingView, office: string): string[] {
  const byId = new Map(v.departments.map((d) => [d.office_id, d]));
  const above: (AccessRule | null)[] = [];
  const seen = new Set([office]);
  for (let p = byId.get(office)?.parent_id ?? ""; p && !seen.has(p); p = byId.get(p)?.parent_id ?? "") {
    seen.add(p);
    const d = byId.get(p);
    if (d) above.push(ownRule(d));
  }
  return (v.models ?? []).filter((m) => above.every((r) => meets(r, m))).map((m) => m.id);
}

/** The models a list rule names, one by one ("all of a provider" becomes its models of today). */
export function pickedModels(r: AccessRule | null, models: ModelChoice[]): string[] {
  if (r?.mode !== "list") return [];
  const known = models.filter((m) => meets(r, m)).map((m) => m.id);
  return [...known, ...(r.models ?? []).filter((x) => !x.endsWith("/*") && !known.includes(x))];
}

export function accessSummary(r: DeptRow): { key: string; vars?: Record<string, string | number> } {
  if (r.own?.mode === "local") return { key: "dmodel.local" };
  if (r.own?.mode === "list") return { key: "dmodel.list", vars: { count: r.own.models?.length ?? 0 } };
  return r.inheritedFrom ? { key: "dmodel.inherited", vars: { name: r.inheritedFrom } } : { key: "dmodel.all" };
}

export function isRuleDirty(a: AccessRule, b: AccessRule): boolean {
  const key = (r: AccessRule) => (r.mode === "list" ? `list:${[...(r.models ?? [])].sort().join("\n")}` : r.mode);
  return key(a) !== key(b);
}
