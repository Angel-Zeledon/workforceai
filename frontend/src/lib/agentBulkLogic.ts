/** "Cambiar varios" and "Clonar agente" (P7). Pure rules: what the form asks, what the server answered and how it is said.
 *  The server decides everything (who may, ceilings, a responsible only lowers); this file only builds the request and
 *  turns the answer into sentences, so the screen never shows a code. Contract: backend/internal/api/agent_bulk.go. */

export type PlainLevel = "ask_all" | "important" | "alone" | "suggest";
export const LEVELS: readonly PlainLevel[] = ["ask_all", "important", "alone", "suggest"];
export const TONES: readonly string[] = ["neutral", "mx", "co", "ar", "cl", "es"];

export interface BulkGrant { connection_id: string; capabilities?: string[] }
export interface BulkChanges {
  tone?: string; level?: PlainLevel; monthly_budget_usd?: number;
  skills_add?: string[]; skills_remove?: string[];
  connections_add?: BulkGrant[]; connections_remove?: string[];
}
export interface BulkRequest { agent_ids: string[]; changes: BulkChanges; dry_run: boolean }

export type ChangeState = "change" | "same" | "refused";
export type AgentState = ChangeState | "partial";
export type BulkField = "tone" | "level" | "budget" | "skill_add" | "skill_remove" | "connection_add" | "connection_remove" | "all";
export interface BulkItem { field: BulkField; item?: string; status: ChangeState; reason?: string }
export interface BulkAgent { id: string; name: string; office_id: string; office_name: string; status: AgentState; changes: BulkItem[] }
export interface BulkSummary { total: number; change: number; same: number; refused: number; partial: number }
export interface BulkAnswer { dry_run: boolean; agents: BulkAgent[]; summary: BulkSummary }

/** What the form holds. A field is only sent when its box is ticked. */
export interface BulkForm {
  tone: { on: boolean; value: string };
  level: { on: boolean; value: PlainLevel };
  budget: { on: boolean; value: string };
  skillsAdd: string[]; skillsRemove: string[];
  connAdd: string[]; connRemove: string[];
}
export const emptyForm = (): BulkForm => ({
  tone: { on: false, value: "neutral" }, level: { on: false, value: "ask_all" }, budget: { on: false, value: "" },
  skillsAdd: [], skillsRemove: [], connAdd: [], connRemove: [],
});

/** The monthly cap as a number, or null while the text is not one (0 = no cap, only the direction may set it). */
export function parseBudget(v: string): number | null {
  const t = v.trim().replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  const n = Number(t);
  return n <= 1_000_000 ? n : null;
}

/** The changes the form asks for (only what is ticked and valid). */
export function changesOf(f: BulkForm): BulkChanges {
  const c: BulkChanges = {};
  if (f.tone.on && TONES.includes(f.tone.value)) c.tone = f.tone.value;
  if (f.level.on) c.level = f.level.value;
  if (f.budget.on) { const n = parseBudget(f.budget.value); if (n !== null) c.monthly_budget_usd = n; }
  if (f.skillsAdd.length) c.skills_add = [...f.skillsAdd];
  if (f.skillsRemove.length) c.skills_remove = [...f.skillsRemove];
  if (f.connAdd.length) c.connections_add = f.connAdd.map((connection_id) => ({ connection_id }));
  if (f.connRemove.length) c.connections_remove = [...f.connRemove];
  return c;
}

export const hasChanges = (c: BulkChanges): boolean => Object.keys(c).length > 0;

/** Why the form cannot be sent yet: "none" (nothing chosen), "budget" (the cap is not a number), "overlap" (the same skill or
 *  connection added and removed), or null. */
export function formIssue(f: BulkForm): "none" | "budget" | "overlap" | null {
  if (f.budget.on && parseBudget(f.budget.value) === null) return "budget";
  if (f.skillsAdd.some((s) => f.skillsRemove.includes(s)) || f.connAdd.some((s) => f.connRemove.includes(s))) return "overlap";
  return hasChanges(changesOf(f)) ? null : "none";
}

export function request(ids: string[], f: BulkForm, dry: boolean): BulkRequest {
  return { agent_ids: [...new Set(ids)], changes: changesOf(f), dry_run: dry };
}

// ---- selection ----

export function toggleId(sel: string[], id: string): string[] {
  return sel.includes(id) ? sel.filter((x) => x !== id) : [...sel, id];
}
/** Marks all of `ids`, or unmarks them all when every one is already marked. */
export function toggleMany(sel: string[], ids: string[]): string[] {
  const all = ids.length > 0 && ids.every((i) => sel.includes(i));
  return all ? sel.filter((s) => !ids.includes(s)) : [...sel, ...ids.filter((i) => !sel.includes(i))];
}
/** The agents of a department, optionally only those holding one position (`positions`: agent -> position id). */
export function pickAgents(entries: { id: string; office_id?: string }[], office: string, positions: Record<string, string>, position: string): string[] {
  return entries.filter((e) => (e.office_id || "general") === office && (!position || positions[e.id] === position)).map((e) => e.id);
}

// ---- the answer, in words ----

export const REASONS = ["not_found", "no_rights", "lead_raise", "ceiling", "blocked", "not_available", "inherited", "other_department",
  "unknown_item", "write_grant", "scope_missing", "no_read_capability", "unavailable", "failed"] as const;

/** i18n key of a reason; a reason nobody wrote a sentence for falls to the generic one. */
export function reasonKey(field: string, reason?: string): string {
  const r = (REASONS as readonly string[]).includes(reason ?? "") ? reason : "failed";
  if (r === "lead_raise") return field === "budget" ? "agbulk.reason.lead_raise_budget" : "agbulk.reason.lead_raise_level";
  if (r === "no_rights" && field === "all") return "agbulk.reason.no_rights_agent";
  return `agbulk.reason.${r}`;
}
export const fieldKey = (f: string): string => `agbulk.field.${f}`;

/** The sentences under the preview: how many change, how many stay and, for each refusal reason, how many agents. */
export function previewParts(a: BulkAnswer): { change: number; same: number; refusals: { key: string; field: string; count: number }[] } {
  const refusals = new Map<string, { key: string; field: string; count: number }>();
  for (const ag of a.agents) {
    const seen = new Set<string>();
    for (const it of ag.changes) {
      if (it.status !== "refused") continue;
      const key = reasonKey(it.field, it.reason);
      const id = `${it.field}|${key}`;
      if (seen.has(id)) continue;
      seen.add(id);
      const cur = refusals.get(id);
      if (cur) cur.count++; else refusals.set(id, { key, field: it.field, count: 1 });
    }
  }
  return { change: a.summary.change + a.summary.partial, same: a.summary.same, refusals: [...refusals.values()] };
}

/** Nothing would change at all (every agent is already as asked, or refused). */
export const nothingToDo = (a: BulkAnswer): boolean => a.summary.change + a.summary.partial === 0;

/** Where the person can clone into: the departments they manage (the direction: all). */
export function cloneTargets<O extends { id: string; can_manage: boolean; general: boolean }>(offices: O[], admin: boolean): O[] {
  return offices.filter((o) => (admin || o.can_manage) && (admin || !o.general));
}
