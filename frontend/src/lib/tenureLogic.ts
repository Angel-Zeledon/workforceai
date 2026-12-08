/**
 * Pure rules of "Ayudantes temporales" and "Copiado del catálogo" (backend/internal/tenure, api/agent_tenure.go).
 * The server decides who may extend or end a stay and when a helper stops; this file only phrases what it says.
 * No React, no network.
 */

export type StayStatus = "active" | "ending" | "ended";

export interface TemporaryInfo {
  ends_on: string; // YYYY-MM-DD, the last day it works
  status: StayStatus;
  days_left: number;
  extensions: number;
  ended_at?: string;
  /** What it had in hand when it ended; only for who may manage it. */
  in_progress?: { id: string; title: string }[];
  in_progress_count: number;
  can_manage: boolean;
  notice_days: number;
  max_days: number;
}

export interface CopiedFrom { catalog_id: string; name: string; office_name: string; at: string }

/** How long a stay may be extended in one click, counted from today. */
export const EXTEND_CHOICES: readonly number[] = [3, 7, 14, 30];

/** "31 de diciembre" / "December 31" for a YYYY-MM-DD date, in the given BCP-47 tag (the date has no time zone). */
export function longDate(iso: string, tag = "es-MX"): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return iso;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return new Intl.DateTimeFormat(tag, { day: "numeric", month: "long", timeZone: "UTC" }).format(d);
}

/** The line of the card: "Ayudante temporal · termina el 31 de diciembre" (past tense once it ended). */
export function stayLine(t: Pick<TemporaryInfo, "status" | "ends_on">, tag?: string): { key: string; vars: { date: string } } {
  return { key: t.status === "ended" ? "helper2.ended" : "helper2.ends", vars: { date: longDate(t.ends_on, tag) } };
}

/** The reminder next to the line while it is about to end: "Termina hoy", "Termina mañana", "Termina en 3 días"; none otherwise. */
export function leftNote(t: Pick<TemporaryInfo, "status" | "days_left">): { key: string; vars: { n: number } } | null {
  if (t.status !== "ending") return null;
  if (t.days_left <= 0) return { key: "helper2.left.today", vars: { n: 0 } };
  if (t.days_left === 1) return { key: "helper2.left.tomorrow", vars: { n: 1 } };
  return { key: "helper2.left.days", vars: { n: t.days_left } };
}

/** What an ended helper does with what it had in hand: names them for who may manage it, counts them for the rest. */
export function inHand(t: Pick<TemporaryInfo, "status" | "in_progress" | "in_progress_count">): { key: string; vars: { n: number; titles: string } } | null {
  if (t.status !== "ended") return null;
  const titles = (t.in_progress ?? []).map((w) => w.title).filter(Boolean).slice(0, 5).join(", ");
  if (t.in_progress_count === 0) return { key: "helper2.inHand.none", vars: { n: 0, titles: "" } };
  if (titles) return { key: "helper2.inHand.named", vars: { n: t.in_progress_count, titles } };
  return { key: "helper2.inHand.count", vars: { n: t.in_progress_count, titles: "" } };
}

/** "Copiado del catálogo: Valeria de Legal". */
export const copiedLine = (c: Pick<CopiedFrom, "name" | "office_name">): { key: string; vars: { name: string; office: string } } =>
  ({ key: "helper2.copied", vars: { name: c.name, office: c.office_name } });

/** The notice shown before confirming a catalog use: a COPY is created in the chosen department. */
export const copyNotice = (officeName: string): { key: string; vars: { office: string } } => ({ key: "helper2.copy.notice", vars: { office: officeName } });

/** Whether a date typed for "hasta" can be sent: complete, not before today, within the longest stay. */
export function untilValid(until: string, today: string, maxDays: number): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(until) || until < today) return false;
  const span = (Date.parse(`${until}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000;
  return Number.isFinite(span) && span <= maxDays - 1;
}

const KNOWN = new Set(["bad_date", "past_date", "too_long", "days_or_date", "not_temporary"]);
/** The message key of a failed change, by the backend's code and then by the status; never the text of the error. */
export function tenureErrKey(err: unknown): string {
  const e = err as { status?: number; code?: string } | null;
  if (e?.code && KNOWN.has(e.code)) return `helper2.err.${e.code}`;
  if (e?.status === 403) return "helper2.err.forbidden";
  if (e?.status === 404) return "helper2.err.notfound";
  return "helper2.err.generic";
}
