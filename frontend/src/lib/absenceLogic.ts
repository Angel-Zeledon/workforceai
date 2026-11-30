/** "Cuando no estoy" (substitute approver): pure rules of the settings card. Contract: backend/internal/api/absences.go. */

export interface Absence { user_id: string; substitute_id: string; from: string; until: string; active: boolean; set_by?: string }
export interface AbsenceMember { user_id: string; name: string; email: string; role: string }

/** `YYYY-MM-DD` of a date in the reader's time zone. */
export const dayInput = (d: Date): string =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** The window the person typed: from the start of the first day to the end of the last one (local time), as ISO instants. */
export function windowOf(fromDay: string, untilDay: string): { from: string; until: string } | null {
  const f = /^(\d{4})-(\d{2})-(\d{2})$/.exec(fromDay), u = /^(\d{4})-(\d{2})-(\d{2})$/.exec(untilDay);
  if (!f || !u) return null;
  const from = new Date(Number(f[1]), Number(f[2]) - 1, Number(f[3]), 0, 0, 0, 0);
  const until = new Date(Number(u[1]), Number(u[2]) - 1, Number(u[3]) + 1, 0, 0, 0, 0);
  if (Number.isNaN(from.getTime()) || Number.isNaN(until.getTime())) return null;
  return { from: from.toISOString(), until: until.toISOString() };
}

/** Why the form cannot be saved yet (a code for the i18n text), or null. */
export function absenceProblem(fromDay: string, untilDay: string, substitute: string, now: Date = new Date()): "substitute" | "dates" | "past" | null {
  if (!substitute) return "substitute";
  const w = windowOf(fromDay, untilDay);
  if (!w || new Date(w.until) <= new Date(w.from)) return "dates";
  if (new Date(w.until) <= now) return "past";
  return null;
}

/** People who may be chosen: not the person themselves, and able to decide approvals (member or above). */
export function substituteChoices(members: AbsenceMember[], me: string): AbsenceMember[] {
  return members.filter((m) => m.user_id !== me && (m.role === "member" || m.role === "admin" || m.role === "owner"))
    .sort((a, b) => (a.name || a.email).localeCompare(b.name || b.email));
}

export const memberLabel = (m: AbsenceMember | undefined, fallback: string): string => (m ? m.name || m.email : fallback);

/** Delegations still running or ahead, earliest first: the ones that already ended are not listed. */
export function openAbsences(all: Absence[], now: Date = new Date()): Absence[] {
  return all
    .filter((a) => new Date(a.until).getTime() > now.getTime())
    .sort((a, b) => new Date(a.from).getTime() - new Date(b.from).getTime() || a.user_id.localeCompare(b.user_id));
}

/** "Active now" once the window has started (the server also stops it at `until`); otherwise it is scheduled. */
export function absenceStatus(a: Absence, now: Date = new Date()): "active" | "upcoming" {
  return new Date(a.from).getTime() <= now.getTime() ? "active" : "upcoming";
}

/** First and last day included, as the form shows them: the server stores the end as the next midnight. */
export function absenceDays(a: Absence): { from: string; until: string } {
  return { from: dayInput(new Date(a.from)), until: dayInput(new Date(new Date(a.until).getTime() - 1)) };
}

/** Replace (or add) the delegation of one person. */
export function upsertAbsence(all: Absence[], next: Absence): Absence[] {
  return [next, ...all.filter((a) => a.user_id !== next.user_id)];
}
