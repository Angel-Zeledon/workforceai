/** Pure rules of the document-retention screen (tested in docRetentionLogic.test.mjs). Contract: backend/internal/docretention and internal/api/document_retention.go. */

export interface DocPolicyDraft { office_id: string; type_id: string; retain_days: string; max_days: string }

/** The two numbers of a policy as days: retain = the longest the company must keep, max = the earliest it must delete (privacy). */
export function policyProblem(d: DocPolicyDraft): string {
  if (!d.type_id) return "docret.err.type";
  const r = Number(d.retain_days || 0), m = Number(d.max_days || 0);
  if (!(r >= 0) || !(m >= 0) || !Number.isInteger(r) || !Number.isInteger(m)) return "docret.err.days";
  if (r === 0 && m === 0) return "docret.err.empty";
  if (m > 0 && r > m) return "docret.err.conflict"; // keeping longer than the privacy limit allows: nothing would be deleted
  return "";
}

/** «365 días» as years and months when it is round: 730 -> 2 años. Returns the i18n key and the number. */
export function daysText(n: number): { key: string; n: number } {
  if (n > 0 && n % 365 === 0) return { key: n === 365 ? "docret.unit.year" : "docret.unit.years", n: n / 365 };
  if (n > 0 && n % 30 === 0 && n < 365) return { key: n === 30 ? "docret.unit.month" : "docret.unit.months", n: n / 30 };
  return { key: n === 1 ? "docret.unit.day" : "docret.unit.days", n };
}

const TONE: Record<string, string> = { due: "text-err", held: "text-warn", conflict: "text-warn", waiting_event: "text-mute", not_due: "text-ok" };
export const stateTone = (s: string): string => TONE[s] ?? "text-mute";

/** The state of a file in the preview, as an i18n key. */
export const stateKey = (s: string): string => `docret.state.${s}`;

/** Whether running the janitor is worth offering: something is due. */
export function hasDue(counts: Record<string, number> | undefined): boolean { return (counts?.due ?? 0) > 0; }

/** The inherited rule of an office, shown as «hereda 365 días de General». */
export function inheritedFrom(from: string[] | undefined, officeName: (id: string) => string): string {
  return (from ?? []).map((id) => (id === "" ? officeName("general") : officeName(id))).join(" › ");
}
