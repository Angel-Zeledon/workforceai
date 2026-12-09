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
