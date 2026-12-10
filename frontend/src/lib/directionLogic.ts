/** Pure logic of the panel of direction (tests: directionLogic.test.mjs). Contract: backend/internal/api/direction.go. */

export interface DirectionRow {
  id: string;
  name: string;
  general: boolean;
  visibility: "open" | "private";
  leads: { user_id: string; name: string }[];
  people: number;
  agents: number;
  work_in_progress: number;
  pending_approvals: number;
  oldest_pending_at: string | null;
  spent_month_usd: number;
  /** null when the organization has no training centre: the line is left out. */
  certified: number | null;
  /** People whose employee training is up to date; certified now counts only leaders and direction (exam certificates). */
  trained?: number | null;
  folder_path: string;
  needs_attention: boolean;
  /** Thumbs of the last 30 days; useful_pct is null while nobody has voted. */
  utility?: { votes: number; useful_pct: number | null } | null;
  /** The tree: the department above ("" for the first level and for General), its level, its readable path, and the totals of
   * the whole branch (people counted once). Older servers do not send them: the panel then shows the flat list. */
  parent_id?: string;
  depth?: number;
  path?: string;
  children?: string[];
  branch?: BranchTotals;
}

export interface BranchTotals {
  departments: number;
  people: number;
  agents: number;
  work_in_progress: number;
  pending_approvals: number;
  spent_month_usd: number;
}

export type DirectionSort = "attention" | "name";

const HOUR = 3600_000;

/** How long the oldest approval has been waiting, in whole hours (0 when none or the date is unreadable). */
export function waitingHours(iso: string | null | undefined, now: number): number {
  if (!iso) return 0;
  const t = Date.parse(iso);
  return Number.isFinite(t) ? Math.max(0, Math.floor((now - t) / HOUR)) : 0;
}

/** The unit and amount to say "waiting for N hours / days"; `lt1h` below the first hour. */
export function waitingParts(iso: string | null | undefined, now: number): { unit: "lt1h" | "hours" | "days"; n: number } {
  const h = waitingHours(iso, now);
  if (h < 1) return { unit: "lt1h", n: 0 };
  if (h < 48) return { unit: "hours", n: h };
  return { unit: "days", n: Math.floor(h / 24) };
}

/** An approval waiting for more than a day is the thing to look at first. */
export const isStale = (iso: string | null | undefined, now: number): boolean => waitingHours(iso, now) >= 24;

/** "Needs attention" first (the oldest waiting approval first, then the most waiting), the quiet ones after by name. */
export function sortRows(rows: DirectionRow[], by: DirectionSort, now: number): DirectionRow[] {
  const out = [...rows];
  const name = (a: DirectionRow, b: DirectionRow) => (a.general === b.general ? a.name.localeCompare(b.name) : a.general ? -1 : 1);
  if (by === "name") return out.sort(name);
  return out.sort((a, b) => {
    if (a.needs_attention !== b.needs_attention) return a.needs_attention ? -1 : 1;
    if (a.needs_attention) {
      const wa = waitingHours(a.oldest_pending_at, now), wb = waitingHours(b.oldest_pending_at, now);
      if (wa !== wb) return wb - wa;
      if (a.pending_approvals !== b.pending_approvals) return b.pending_approvals - a.pending_approvals;
    }
    return name(a, b);
  });
}

/** The responsible people as one line ("Marta Soto, Rodrigo Pineda"); "" when there are none. */
export const leadsLine = (r: DirectionRow): string => r.leads.map((l) => l.name).filter(Boolean).join(", ");

/** How many offices have something waiting: the one sentence at the top of the panel. */
export const attentionCount = (rows: DirectionRow[]): number => rows.filter((r) => r.needs_attention).length;

/** Where "Entrar" goes: General is the whole office (as direction lands), a department opens its files. */
export function enterHref(r: Pick<DirectionRow, "id" | "general">): string {
  return r.general ? "/" : `/d/${encodeURIComponent(r.id)}`;
}

/** A department in the tree of direction: the row, its level (General is 0) and the departments hanging from it. */
export interface TreeNode { row: DirectionRow; level: number; children: TreeNode[] }

/** The server sends the tree: with it the panel can show branches; without it (an older server) only the list. */
export const hasTree = (rows: DirectionRow[]): boolean => rows.some((r) => r.parent_id) || rows.some((r) => (r.children?.length ?? 0) > 0);

/**
 * The rows as a tree under General: a department whose parent is empty, General or unknown hangs from General (never lost),
 * and a loop in the data (it cannot happen, the server refuses it) is cut instead of followed. Siblings go by name.
 */
export function buildTree(rows: DirectionRow[]): TreeNode[] {
  const byId = new Map(rows.map((r) => [r.id, r]));
  const general = rows.find((r) => r.general);
  const parentOf = (r: DirectionRow): string => {
    if (r.general) return "";
    const p = r.parent_id ?? "";
    return p && p !== r.id && byId.has(p) ? p : general ? general.id : "";
  };
  const kids = new Map<string, DirectionRow[]>();
  for (const r of rows) { const p = parentOf(r); kids.set(p, [...(kids.get(p) ?? []), r]); }
  const seen = new Set<string>();
  const build = (r: DirectionRow, level: number): TreeNode => {
    seen.add(r.id);
    const list = (kids.get(r.id) ?? []).filter((c) => !seen.has(c.id)).sort((a, b) => a.name.localeCompare(b.name));
    return { row: r, level, children: level >= 64 ? [] : list.map((c) => build(c, level + 1)) };
  };
  const roots = (kids.get("") ?? []).sort((a, b) => (a.general === b.general ? a.name.localeCompare(b.name) : a.general ? -1 : 1));
  const out = roots.map((r) => build(r, 0));
  // whatever a loop left out is shown at the top rather than hidden
  for (const r of rows) if (!seen.has(r.id)) out.push(build(r, 0));
  return out;
}

/** The nodes to draw, in order: a collapsed branch hides what is under it. */
export function visibleNodes(roots: TreeNode[], collapsed: ReadonlySet<string>): TreeNode[] {
  const out: TreeNode[] = [];
  const walk = (n: TreeNode) => { out.push(n); if (!collapsed.has(n.row.id)) n.children.forEach(walk); };
  roots.forEach(walk);
  return out;
}

/** The ids of a department and everything under it (a branch cannot be moved under itself). */
export function branchIds(roots: TreeNode[], id: string): Set<string> {
  const out = new Set<string>();
  const add = (n: TreeNode) => { out.add(n.row.id); n.children.forEach(add); };
  const find = (n: TreeNode): TreeNode | null => (n.row.id === id ? n : n.children.map(find).find(Boolean) ?? null);
  const hit = roots.map(find).find(Boolean);
  if (hit) add(hit);
  return out;
}

/** The totals to show on a node: its branch when the server sent them, its own numbers otherwise. */
export function nodeTotals(r: DirectionRow): BranchTotals {
  return r.branch ?? { departments: 1, people: r.people, agents: r.agents, work_in_progress: r.work_in_progress, pending_approvals: r.pending_approvals, spent_month_usd: r.spent_month_usd };
}
