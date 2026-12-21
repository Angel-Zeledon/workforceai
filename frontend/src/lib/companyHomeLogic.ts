// «Empresa» (/empresa): the one place of the direction. Pure rules of its tabs: which function opens which tab, how old
// addresses (/direccion, /admin) land here, and which waiting items are for the direction to decide. The server still
// decides what each person may read or change; this only presents. Tests: companyHomeLogic.test.mjs.
import type { DirectionFunction, FunctionArea } from "./functionsLogic"; // type only: no import at run time (node --test)

const FUNCTIONS: readonly DirectionFunction[] = ["business", "platform", "compliance", "finance"];

export const COMPANY_TABS = ["departments", "results", "rollout", "pilots", "budget", "traces", "reviews", "platform"] as const;
export type CompanyTab = (typeof COMPANY_TABS)[number];

/** The area of functionsLogic.AREA_FUNCTIONS that opens each tab: who sees what is decided there, not in a second list. */
export const TAB_AREA: Record<CompanyTab, FunctionArea> = {
  departments: "direction",
  results: "direction",
  rollout: "direction",
  pilots: "billing", // as in the old direction panel: finance and the business direction
  budget: "billing",
  traces: "audit",
  reviews: "audit",
  platform: "platform",
};

/** `showArea` of functionsLogic (injected so this file needs no import at run time). */
export type AreaCheck = (held: string[] | null, area: FunctionArea) => boolean;

/** Address word of each tab (?tab=). */
export const TAB_SLUG: Record<CompanyTab, string> = {
  departments: "departamentos", results: "resultados", rollout: "despliegue", pilots: "pilotos",
  budget: "presupuesto", traces: "trazabilidad", reviews: "revisiones", platform: "seguridad",
};

/** Sections inside a tab (?s=), in the order they are offered. */
export const TAB_SECTIONS: Record<CompanyTab, readonly string[]> = {
  departments: [],
  results: ["outcomes", "adoption", "reports", "okr", "portfolio", "board"],
  rollout: [],
  pilots: [],
  budget: ["annual", "chargeback", "sla", "spend", "contract", "controls", "capture", "authority", "p2p", "expenses", "pack"],
  traces: ["sessions", "audit", "retention"],
  reviews: ["access", "allowances", "redteam"],
  platform: ["identity", "model", "members", "connections", "protection", "slo", "kill", "channels", "api", "policies", "queue", "redteam"],
};

/** Tabs a person sees. `held` null (unknown, or the open demo): all of them, the server answers for what is theirs. */
export function visibleTabs(held: string[] | null, show: AreaCheck): CompanyTab[] {
  return COMPANY_TABS.filter((tab) => show(held, TAB_AREA[tab]));
}

const SLUG_TO_TAB = new Map<string, CompanyTab>(COMPANY_TABS.map((t) => [TAB_SLUG[t], t]));

/** The tab an address asks for, or the first one the person sees (null when they see none). */
export function resolveTab(raw: string | null | undefined, held: string[] | null, show: AreaCheck): CompanyTab | null {
  const tabs = visibleTabs(held, show);
  const asked = SLUG_TO_TAB.get(raw ?? "");
  if (asked && tabs.includes(asked)) return asked;
  return tabs[0] ?? null;
}

/** The section of a tab an address asks for (the first one by default; null for tabs without sections). */
export function resolveSection(tab: CompanyTab, raw: string | null | undefined): string | null {
  const list = TAB_SECTIONS[tab];
  if (list.length === 0) return null;
  return list.includes(raw ?? "") ? (raw as string) : list[0];
}

/** Address of a tab (and section, and any extra detail such as the department to look at). */
export function companyHref(tab: CompanyTab, section?: string | null, extra?: Record<string, string>): string {
  const q = new URLSearchParams({ tab: TAB_SLUG[tab] });
  if (section) q.set("s", section);
  for (const [k, v] of Object.entries(extra ?? {})) if (v) q.set(k, v);
  return `/empresa?${q.toString()}`;
}

/** The functions the person holds, in the fixed order (unknown ones dropped). */
export function heldFunctions(held: string[] | null): DirectionFunction[] {
  return held === null ? [...FUNCTIONS] : FUNCTIONS.filter((f) => held.includes(f));
}

/** Old addresses: where /direccion?tab= and /admin?tab= land now. */
const DIRECCION: Record<string, [CompanyTab, string?]> = {
  hoy: ["departments"], today: ["departments"], departamentos: ["departments"],
  adopcion: ["results", "adoption"], adoption: ["results", "adoption"],
  resultados: ["results", "outcomes"], outcomes: ["results", "outcomes"],
  imputacion: ["budget", "chargeback"], chargeback: ["budget", "chargeback"],
  presupuesto: ["budget", "annual"], budget: ["budget", "annual"],
  plazos: ["budget", "sla"], sla: ["budget", "sla"],
  servicio: ["platform", "slo"], service: ["platform", "slo"],
  trazas: ["traces", "sessions"], traces: ["traces", "sessions"],
  revisiones: ["reviews"], reviews: ["reviews"],
  pilotos: ["pilots"], pilots: ["pilots"],
  despliegue: ["rollout"], rollout: ["rollout"],
};
const ADMIN: Record<string, [CompanyTab, string?]> = {
  spend: ["budget", "spend"], members: ["platform", "members"], reports: ["results", "reports"], audit: ["traces", "audit"],
  retention: ["traces", "retention"], queue: ["platform", "queue"], api: ["platform", "api"], policies: ["platform", "policies"],
  controls: ["budget", "controls"], redteam: ["platform", "redteam"],
};

/** `from`: the old route; `search`: its query string. Other parameters (pilot, …) are kept. */
export function legacyTarget(from: "direccion" | "admin", search: string): string {
  const q = new URLSearchParams(search);
  const table = from === "direccion" ? DIRECCION : ADMIN;
  const hit = table[q.get("tab") ?? ""] ?? (from === "admin" ? (["budget", "spend"] as [CompanyTab, string]) : (["departments"] as [CompanyTab]));
  q.delete("tab");
  const extra: Record<string, string> = {};
  q.forEach((v, k) => { extra[k] = v; });
  return companyHref(hit[0], hit[1], extra);
}

/** Kinds of waiting items the direction decides (budget overruns, quota, pilots reaching their date, private-department access). */
const DECISION_KINDS = new Set(["overage", "quota", "pilot", "exceptional"]);

interface DecisionItem { kind: string; id: string; target: string; office_id?: string; office_name?: string }

/** The items of «Para decidir»: what is for the direction, in the order the server sent them. */
export function decisionItems<T extends DecisionItem>(items: readonly T[], limit = 5): T[] {
  return items.filter((i) => DECISION_KINDS.has(i.kind) || /(rollout|despliegue|\/empresa)/.test(i.target)).slice(0, limit);
}

/** Where to read what happened behind a department or a decision: the traces of that department. */
export function traceHref(officeName?: string): string {
  return companyHref("traces", "sessions", officeName ? { dept: officeName } : undefined);
}

/** Keeps only the traces of one department (by its name) when the address asks for it. */
export function filterByDept<T extends { office_name?: string }>(rows: readonly T[], dept: string | null | undefined): T[] {
  return dept ? rows.filter((r) => r.office_name === dept) : [...rows];
}
