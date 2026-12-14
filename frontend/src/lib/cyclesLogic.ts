/** The calendar of a department («Mi departamento» › Calendario) and the chat suggestions that follow the cycle. Pure:
 *  tests in cyclesLogic.test.mjs. The server decides who sees what and which dates a department has; this only decides what to draw. */
import type { CycleExtra, CycleItem, CycleSuggestion, CycleTask } from "./cyclesApi";

/** Where a task stands, for the badge: not switched on, on, paused (by a person or by the system), its schedule is gone,
 *  or its agent left (it keeps running with the department's assistant). */
export type TaskState = "none" | "off" | "on" | "paused" | "broken" | "agent_left";

export function taskState(t: CycleTask | undefined): TaskState {
  if (!t) return "none";
  const a = t.active;
  if (!a) return "off";
  if (a.broken) return "broken";
  if (!a.enabled) return "paused";
  if (a.agent_state === "left") return "agent_left";
  return "on";
}

/** Something the leader has to look at: a broken schedule, an agent that left, a task the system paused. */
export const needsAttention = (s: TaskState, t?: CycleTask): boolean => s === "broken" || s === "agent_left" || (s === "paused" && !!t?.active?.paused_reason);

/** Group the dates by month, in order ("2026-12": [...]). */
export function byMonth(items: CycleItem[]): { month: string; items: CycleItem[] }[] {
  const out: { month: string; items: CycleItem[] }[] = [];
  for (const it of items) {
    const m = it.date.slice(0, 7);
    const last = out[out.length - 1];
    if (last && last.month === m) last.items.push(it);
    else out.push({ month: m, items: [it] });
  }
  return out;
}

/** How far a date is: «hoy», «mañana» or «en N días» as a key and its variable. */
export function dueParts(daysUntil: number): { key: "cyc.due.today" | "cyc.due.tomorrow" | "cyc.due.days" | "cyc.due.past"; n: number } {
  if (daysUntil < 0) return { key: "cyc.due.past", n: -daysUntil };
  if (daysUntil === 0) return { key: "cyc.due.today", n: 0 };
  if (daysUntil === 1) return { key: "cyc.due.tomorrow", n: 1 };
  return { key: "cyc.due.days", n: daysUntil };
}

/** Does this item need the leader's care today: a legal date within a week, or one of its tasks asking for attention. */
export function isUrgent(it: CycleItem): boolean {
  return (it.legal && it.days_until <= 7) || needsAttention(taskState(it.task), it.task);
}

/** The first N dates of the department for the summary: legal ones and the ones with a task come first when they tie. */
export function upcoming(items: CycleItem[], n: number): CycleItem[] {
  return items
    .filter((i) => i.cadence !== "daily")
    .slice()
    .sort((a, b) => a.date.localeCompare(b.date) || Number(b.legal) - Number(a.legal))
    .slice(0, n);
}

const ISO = /^\d{4}-\d{2}-\d{2}$/;

/** Adds an own day (a company holiday) to the list; refuses a bad date, a repeated date or an empty name (key of the problem). */
export function addExtra(list: CycleExtra[], date: string, name: string): { list: CycleExtra[]; error?: "cyc.extra.badDate" | "cyc.extra.dup" | "cyc.extra.noName" } {
  const d = date.trim();
  const ok = ISO.test(d) && !Number.isNaN(Date.parse(`${d}T00:00:00Z`)) && new Date(`${d}T00:00:00Z`).toISOString().slice(0, 10) === d;
  if (!ok) return { list, error: "cyc.extra.badDate" };
  if (list.some((e) => e.date === d)) return { list, error: "cyc.extra.dup" };
  if (!name.trim()) return { list, error: "cyc.extra.noName" };
  return { list: [...list, { date: d, name: name.trim() }].sort((a, b) => a.date.localeCompare(b.date)) };
}

export const removeExtra = (list: CycleExtra[], date: string): CycleExtra[] => list.filter((e) => e.date !== date);

/** The chat suggestions: the ones of the moment of the cycle first, then the usual ones of the role, no repeats, at most `max`. */
export function mergeSuggestions(cycle: CycleSuggestion[], fallback: string[], max = 4): { text: string; cycle: boolean; when?: CycleSuggestion["when"] }[] {
  const seen = new Set<string>();
  const out: { text: string; cycle: boolean; when?: CycleSuggestion["when"] }[] = [];
  for (const s of cycle) {
    const k = s.text.trim().toLowerCase();
    if (!k || seen.has(k)) continue;
    seen.add(k);
    out.push({ text: s.text, cycle: true, when: s.when });
    if (out.length >= max) return out;
  }
  for (const f of fallback) {
    const k = f.trim().toLowerCase();
    if (!k || seen.has(k)) continue;
    seen.add(k);
    out.push({ text: f, cycle: false });
    if (out.length >= max) break;
  }
  return out;
}

/** Hour as «09:00». */
export const hourLabel = (h: number): string => `${String(h).padStart(2, "0")}:00`;

/** The agents of the department that fit a role first, then the rest, for the picker of a task. */
export function agentChoices<T extends { id: string; role: string }>(agents: T[], role: string): T[] {
  return agents.slice().sort((a, b) => Number(b.role === role) - Number(a.role === role));
}
