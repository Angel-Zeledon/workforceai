// Pure logic of the one sidebar everybody has (owner redesign 2026-12-13): what each profile sees in it. The server still
// decides access on every route; this only decides what is drawn. No React, no network.
import type { FunctionArea } from "./functionsLogic"; // type only: a logic module needs no other at run time (node --test)

/** The two areas the menu asks about, as AREA_FUNCTIONS in functionsLogic.ts says (navLogic.test.mjs checks they agree). */
export const NAV_AREA_FUNCTIONS: Partial<Record<FunctionArea, readonly string[]>> = { direction: ["business"], platform: ["platform"] };
const showArea = (held: string[] | null, a: FunctionArea) => held === null || (NAV_AREA_FUNCTIONS[a] ?? []).some((f) => held.includes(f));

/** The old sections that stay reachable by URL; only some of them are listed under «Más herramientas». */
export type MoreId = "office" | "chats" | "projects" | "xreq" | "meetings" | "goals" | "people" | "offices" | "agents" | "skills" | "customers" | "connections" | "catalog";

export interface NavInput {
  /** GET /me/home level ("person" | "department" | "direction" | "administration"); undefined while it loads */
  level?: string;
  /** the person leads at least one office that is not the whole company's */
  leadsOffice: boolean;
  /** functions of direction held (GET /me/functions); null = not known */
  held: string[] | null;
  /** owner or administrator role */
  isAdmin: boolean;
  /** an employee turned on «Ver la app completa» in Ajustes */
  preferFull: boolean;
  /** what waits for this person */
  pending: number;
}

export interface NavPlan {
  newChat: true;
  needsYou: boolean;
  myFiles: true;
  /** «Mi departamento» → /departamento */
  department: boolean;
  /** «Empresa» → /empresa */
  company: boolean;
  /** «Más herramientas»: only the sections their permissions allow, in this order */
  more: MoreId[];
}

const hasFunction = (held: string[] | null) => held !== null && held.length > 0;

/** Whether the person is part of direction: holds a function, is owner/admin or lands on the direction/administration home. */
export function isDirection(i: Pick<NavInput, "level" | "held" | "isAdmin">): boolean {
  return i.isAdmin || hasFunction(i.held) || i.level === "direction" || i.level === "administration";
}

/** Whether the person leads an office («Mi departamento»). */
export function isLeader(i: Pick<NavInput, "level" | "leadsOffice">): boolean {
  return i.leadsOffice || i.level === "department";
}

const ORDER: MoreId[] = ["office", "chats", "projects", "xreq", "meetings", "goals", "people", "offices", "agents", "skills", "catalog", "customers", "connections"];
const BASE_MORE: MoreId[] = ["office", "chats", "projects", "xreq", "meetings", "goals"];

/** The sections listed under «Más herramientas»: leaders, direction and (once they asked for it) employees; each only where the permissions reach. */
export function moreTools(i: NavInput): MoreId[] {
  const leader = isLeader(i);
  const direction = isDirection(i);
  if (!leader && !direction && !i.preferFull) return [];
  const out = new Set<MoreId>(BASE_MORE);
  if (leader || direction) { out.add("people"); out.add("agents"); out.add("skills"); }
  if (leader) { out.add("offices"); out.add("catalog"); }
  const has = (a: FunctionArea) => direction && (i.isAdmin || showArea(i.held, a));
  if (has("direction")) { out.add("offices"); out.add("customers"); }
  if (has("platform")) { out.add("connections"); out.add("offices"); out.add("catalog"); }
  return ORDER.filter((x) => out.has(x));
}

/** What the sidebar shows for this person. */
export function navPlan(i: NavInput): NavPlan {
  const direction = isDirection(i);
  return {
    newChat: true,
    // an employee only sees «Te necesitan» when something waits; leaders and direction always have it
    needsYou: i.pending > 0 || isLeader(i) || direction,
    myFiles: true,
    department: isLeader(i),
    company: direction,
    more: moreTools(i),
  };
}

export type ConvGroup = "today" | "week" | "before";

/** Today / the last 7 days / before, from the moment the conversation moved. */
export function convGroup(updatedAt: string, now: Date): ConvGroup {
  const t = new Date(updatedAt);
  if (Number.isNaN(t.getTime())) return "before";
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (t.getTime() >= startToday) return "today";
  if (t.getTime() >= startToday - 6 * 86400000) return "week";
  return "before";
}

/** The history grouped in order Hoy / Esta semana / Antes (empty groups are dropped), newest first inside each. */
export function groupConversations<T extends { updated_at: string }>(rows: T[], now: Date): { group: ConvGroup; rows: T[] }[] {
  const sorted = [...rows].sort((a, b) => (a.updated_at < b.updated_at ? 1 : a.updated_at > b.updated_at ? -1 : 0));
  return (["today", "week", "before"] as const)
    .map((group) => ({ group, rows: sorted.filter((r) => convGroup(r.updated_at, now) === group) }))
    .filter((g) => g.rows.length > 0);
}

/** «Buenos días» before noon, «Buenas tardes» until 8 pm, «Buenas noches» after. */
export function greetingPart(now: Date): "morning" | "afternoon" | "evening" {
  const h = now.getHours();
  return h < 12 ? "morning" : h < 20 ? "afternoon" : "evening";
}

/** «Ventas › Cuentas clave»: the path of the department the person belongs to (the most specific one), else the fallback. */
export function departmentPath(offices: { name: string; path?: string; general: boolean; is_member: boolean; is_lead: boolean; depth?: number }[] | null | undefined, fallback: string): string {
  const mine = (offices ?? []).filter((o) => !o.general && (o.is_member || o.is_lead));
  if (!mine.length) return fallback;
  const deepest = [...mine].sort((a, b) => (b.depth ?? 1) - (a.depth ?? 1))[0];
  return deepest.path || deepest.name;
}

/** The first word of a name, for the greeting. */
export function firstName(name: string | null | undefined): string {
  const w = (name ?? "").trim().split(/\s+/)[0] ?? "";
  return w.includes("@") ? w.split("@")[0] : w;
}
