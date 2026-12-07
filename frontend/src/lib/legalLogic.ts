/** Pure rules of the legal hold and compliance screens (tested in legalLogic.test.mjs). */

export type HoldScope = "org" | "department" | "person";

export interface HoldDraft { scope: HoldScope; target: string; reason: string; date: string }

/** What is missing before a hold can be opened ("" = nothing). Returns the i18n key of the problem. */
export function holdProblem(d: HoldDraft, today: string): string {
  if (d.scope !== "org" && !d.target.trim()) return d.scope === "person" ? "legal.err.person" : "legal.err.department";
  if (d.reason.trim().length < 3) return "legal.err.reason";
  if (d.date && d.date > today) return "legal.err.future";
  return "";
}

export interface SearchDraft { person: string; department: string; from: string; to: string; text: string; kinds: string[] }

/** The search needs at least one criterion: an export of the whole company with no filter is almost never wanted. */
export function searchProblem(s: SearchDraft): string {
  if (!s.person && !s.department && !s.from && !s.to && !s.text.trim()) return "legal.err.noFilter";
  if (s.from && s.to && s.to < s.from) return "legal.err.dates";
  return "";
}

/** Total rows of a summary (only the kinds asked for). */
export function totalRows(counts: Record<string, number>): number {
  return Object.values(counts).reduce((a, b) => a + b, 0);
}

/** A cell of the preview, cut so a long message does not stretch the table. */
export function cell(v: string | undefined, max = 140): string {
  const s = (v ?? "").replace(/\s+/g, " ").trim();
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

/** Whether the person can use the export: the owner always, an administrator only when delegated. */
export function canExport(role: string | undefined, access: { can_export: boolean } | null): boolean {
  if (role === "owner") return true;
  return !!access?.can_export;
}
