/** Pure logic of the adoption tab of the panel of direction (tests: adoptionLogic.test.mjs). Contract: backend/internal/api/direction_adoption.go. Use only: nothing here measures savings. */

export interface AdoptionWeek {
  start: string; // Monday, YYYY-MM-DD (UTC)
  active_people: number;
  conversations: number;
  requests_done: number;
  approvals_decided: number;
  avg_decision_hours: number | null;
}

export interface AdoptionDept {
  id: string;
  name: string;
  general: boolean;
  visibility: "open" | "private";
  /** a private office the viewer is not part of: numbers only, no names */
  counts_only: boolean;
  /** fewer people than the smallest group the company shows: no figures of use at all (min_group is that size) */
  suppressed?: boolean;
  min_group?: number;
  people: number;
  active_people_range: number;
  not_started_count: number;
  not_started: { user_id: string; name: string }[];
  certified: number | null;
  /** People whose employee training is up to date; certified now counts only leaders and direction. */
  trained?: number | null;
  weeks: AdoptionWeek[];
  totals: { conversations: number; requests_done: number; approvals_decided: number; avg_decision_hours: number | null };
  top_agents: { agent_id: string; name: string; uses: number }[];
  agents_used: number;
}

/** person_detail: the company turned on the use by name (with its legal basis); without it the names of the people who have not started are not sent. */
export interface AdoptionReport { weeks: string[]; departments: AdoptionDept[]; person_detail?: boolean }

export const ADOPTION_RANGES = [4, 8, 12] as const;

/** Share of the people with access who were active in a week, 0..100 (0 when nobody has access). */
export function activePct(active: number, people: number): number {
  if (people <= 0) return 0;
  return Math.min(100, Math.round((active / people) * 100));
}

/** Height of a bar in a chart of `max` as 100%: at least 2% when there is something, so it is seen. */
export function barPct(value: number, max: number): number {
  if (value <= 0 || max <= 0) return 0;
  return Math.max(2, Math.round((value / max) * 100));
}

/** The week a bar shows as a short label ("24 feb"), from the Monday date, in UTC. */
export function weekLabel(start: string, locale: string): string {
  const d = new Date(`${start}T00:00:00Z`);
  if (!Number.isFinite(d.getTime())) return start;
  return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", timeZone: "UTC" }).format(d);
}

/** "2 h" / "35 min": how long people took to decide, null when nothing was decided. */
export function decisionTimeParts(hours: number | null | undefined): { unit: "none" | "min" | "hours"; n: number } {
  if (hours == null || !Number.isFinite(hours)) return { unit: "none", n: 0 };
  if (hours < 1) return { unit: "min", n: Math.max(1, Math.round(hours * 60)) };
  return { unit: "hours", n: Math.round(hours * 10) / 10 };
}

/** Stop a spreadsheet from running a cell as a formula, and quote what needs it (RFC 4180). */
export function csvCell(v: string | number | null | undefined): string {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s) && typeof v !== "number") s = `'${s}`;
  return /[",\r\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

const line = (cells: (string | number | null | undefined)[]) => cells.map(csvCell).join(",");

export interface WeeksCsvLabels { department: string; week: string; people: string; active: string; conversations: string; done: string; decided: string; hours: string; general: string }

/** One row per department and week. `hours` is empty when nothing was decided that week. */
export function weeksCsv(depts: AdoptionDept[], l: WeeksCsvLabels): string {
  const rows = [line([l.department, l.week, l.people, l.active, l.conversations, l.done, l.decided, l.hours])];
  for (const d of depts) {
    for (const w of d.weeks) {
      rows.push(line([d.general ? l.general : d.name, w.start, d.people, w.active_people, w.conversations, w.requests_done, w.approvals_decided, w.avg_decision_hours]));
    }
  }
  return rows.join("\r\n") + "\r\n";
}

export interface PeopleCsvLabels { department: string; person: string; general: string }

/** The people who have not started, per department (a department shown as counts only has no names to list). */
export function notStartedCsv(depts: AdoptionDept[], l: PeopleCsvLabels): string {
  const rows = [line([l.department, l.person])];
  for (const d of depts) for (const p of d.not_started) rows.push(line([d.general ? l.general : d.name, p.name || p.user_id]));
  return rows.join("\r\n") + "\r\n";
}

/** Download a text as a file (client side: the report is already on screen, so nothing else is fetched). */
export function downloadText(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob(["﻿" + text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
