/**
 * Sources of a deliverable (audit 2026-12-09, «datos y conocimiento»): the backend records what the task really read
 * (files with version and hash, connector queries, memories, previous tasks). Pure helpers: no React, no network.
 */

export type SourceKind = "file" | "conn" | "memory" | "report" | "task" | "request";

export interface OutputSource {
  kind: SourceKind | string; title?: string; ref?: string;
  file_id?: string; path?: string; version?: number; sha256?: string;
  provider?: string; tool?: string; query?: string; items?: number; read_at?: string;
}

export interface OutputReviewer { kind: string; by?: string[]; note?: string; at: string }

export interface SourcedOutput { sources?: OutputSource[] | null; no_sources?: boolean; reviewed_by?: OutputReviewer[] | null }

/** The state of the sources of an output: listed, missing in a financial deliverable (warning), or nothing to say. */
export function sourcesState(o: SourcedOutput | null | undefined): "listed" | "missing" | "none" {
  if (!o) return "none";
  if ((o.sources ?? []).length > 0) return "listed";
  return o.no_sources ? "missing" : "none";
}

/** First characters of a hash, enough to compare by eye ("a1b2c3d4e5f6"). */
export function shortHash(h: string | undefined): string {
  const s = (h ?? "").trim().toLowerCase();
  return /^[0-9a-f]{8,}$/.test(s) ? s.slice(0, 12) : "";
}

/** The label of a source: what the person recognizes (a file name, the tool, the title). */
export function sourceLabel(s: OutputSource): string {
  const name = (s.title ?? "").trim();
  if (s.kind === "file") return name || (s.path ?? "").split("/").filter(Boolean).pop() || "";
  if (s.kind === "conn") return [s.tool, s.provider].filter(Boolean).join(" · ");
  return name;
}

/** The instructions of a skill (SKILL.md) are the agent's own: they are never a source the person can cite. */
export function isSkillFilePath(path: string | undefined): boolean {
  const p = (path ?? "").trim().toLowerCase().split("\\").join("/");
  return p === "skill.md" || p.endsWith("/skill.md");
}

/** Sources grouped by kind in the order the list is read (files first, then platforms, memory, previous work). */
export function groupSources(list: OutputSource[] | null | undefined): { kind: string; items: OutputSource[] }[] {
  const order = ["file", "conn", "memory", "report", "task", "request"];
  const by = new Map<string, OutputSource[]>();
  for (const s of list ?? []) {
    if (s.kind === "file" && (isSkillFilePath(s.path) || isSkillFilePath(s.title))) continue;
    by.set(s.kind, [...(by.get(s.kind) ?? []), s]);
  }
  return [...by.keys()].sort((a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99)).map((kind) => ({ kind, items: by.get(kind) ?? [] }));
}

/** Reviewers that count: signed by at least one person. */
export function signedReviewers(o: SourcedOutput | null | undefined): OutputReviewer[] {
  return (o?.reviewed_by ?? []).filter((r) => (r.by ?? []).length > 0);
}
