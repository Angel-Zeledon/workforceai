// Pure rules of the playbook editor, the tracked changes list and the template card (run the tests: npm run test:unit).
// Contract: backend/internal/api/docassets.go and backend/internal/docassets.

export interface Clause { type: string; standard: string; fallbacks: string[]; red_lines: string[]; notes?: string }
export interface Playbook {
  department_id: string; version: number; name: string; clauses: Clause[]; note?: string; created_by?: string; created_at: string;
  /** Set when the playbook comes from a department above. */
  from_department?: string;
}
export interface PlaybookVersionRow { version: number; note?: string; created_by?: string; created_at: string; clauses: number }
export interface DeckTemplate { department_id: string; file_name: string; layouts: string[]; uploaded_by?: string; uploaded_at: string; size: number; from_department?: string }
export interface Change { id: number; kind: "insertion" | "deletion" | "comment"; author: string; date: string; text: string }

/** An empty clause to fill in. */
export const blankClause = (): Clause => ({ type: "", standard: "", fallbacks: [], red_lines: [], notes: "" });

/** One item per line: the way a person edits a list of fallbacks or red lines. */
export const linesToList = (s: string): string[] => s.split("\n").map((x) => x.trim()).filter(Boolean);
export const listToLines = (l: string[] | undefined): string => (l ?? []).join("\n");

/** What stops the playbook from being saved: no clause, a clause without a type, a repeated type, a clause with nothing to compare. */
export type PlaybookProblem = "empty" | "type" | "repeated" | "content";
export function playbookProblem(cs: Clause[]): { problem: PlaybookProblem; index: number } | null {
  if (cs.length === 0) return { problem: "empty", index: -1 };
  const seen = new Set<string>();
  for (let i = 0; i < cs.length; i++) {
    const c = cs[i];
    const t = c.type.trim().toLowerCase();
    if (!t) return { problem: "type", index: i };
    if (seen.has(t)) return { problem: "repeated", index: i };
    seen.add(t);
    if (!c.standard.trim() && c.red_lines.length === 0) return { problem: "content", index: i };
  }
  return null;
}

/** The clauses as the server wants them (trimmed, empty lines dropped). */
export function cleanClauses(cs: Clause[]): Clause[] {
  return cs.map((c) => ({
    type: c.type.trim(), standard: c.standard.trim(), notes: (c.notes ?? "").trim(),
    fallbacks: c.fallbacks.map((x) => x.trim()).filter(Boolean), red_lines: c.red_lines.map((x) => x.trim()).filter(Boolean),
  }));
}

/** Insertions, deletions and comments counted for the header of the panel. */
export function changeCounts(cs: Change[]): { insertion: number; deletion: number; comment: number; total: number } {
  const n = { insertion: 0, deletion: 0, comment: 0, total: 0 };
  for (const c of cs) { n[c.kind]++; if (c.kind !== "comment") n.total++; }
  return n;
}

/** Only insertions and deletions can be accepted or rejected; comments stay. */
export const resolvable = (cs: Change[]): Change[] => cs.filter((c) => c.kind !== "comment");

/** A short "who, when" line. Dates that do not parse are shown as they came. */
export function whoWhen(c: Pick<Change, "author" | "date">, locale = "es"): string {
  const d = new Date(c.date);
  const when = isNaN(d.getTime()) ? c.date : d.toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" });
  return [c.author, when].filter(Boolean).join(" · ");
}

/** The plain reason a template upload is refused before it leaves the browser. */
export type TemplateProblem = "type" | "macros" | "size";
export function templateProblem(name: string, size: number): TemplateProblem | null {
  const n = name.toLowerCase();
  if (n.endsWith(".pptm") || n.endsWith(".potm")) return "macros";
  if (!n.endsWith(".potx") && !n.endsWith(".pptx")) return "type";
  if (size <= 0 || size > 20 << 20) return "size";
  return null;
}
