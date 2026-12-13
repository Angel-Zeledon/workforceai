import type { DlpAction, DlpDetector, DlpDirection, DlpRule, DlpRuleBody, DlpScope } from "./dlpApi";

export const KEYWORDS_DETECTOR = "keywords";
export const MAX_KEYWORDS = 50;
export const MAX_NOTE = 300;

/** "a, b\nc" -> ["a","b","c"] without blanks or repeats (case-insensitive). */
export function splitKeywords(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(/[,\n;]/)) {
    const w = raw.trim();
    if (!w || seen.has(w.toLowerCase())) continue;
    seen.add(w.toLowerCase());
    out.push(w);
  }
  return out;
}

export interface DlpDraft { scope: DlpScope; target_id: string; direction: DlpDirection; detectors: string[]; keywords: string; action: DlpAction; note: string }
export const emptyDlpDraft = (scope: DlpScope, target_id: string): DlpDraft => ({ scope, target_id, direction: "out", detectors: [], keywords: "", action: "mask", note: "" });
export const draftOfRule = (r: DlpRule): DlpDraft => ({ scope: r.scope, target_id: r.target_id, direction: r.direction, detectors: [...r.detectors], keywords: (r.keywords ?? []).join(", "), action: r.action, note: r.note ?? "" });

export type DlpIssue = "target_required" | "detectors_required" | "keywords_required" | "keywords_many" | "note_long";
export function dlpIssue(d: DlpDraft): DlpIssue | null {
  if (!d.target_id) return "target_required";
  if (d.detectors.length === 0) return "detectors_required";
  if (d.detectors.includes(KEYWORDS_DETECTOR)) {
    const k = splitKeywords(d.keywords);
    if (k.length === 0) return "keywords_required";
    if (k.length > MAX_KEYWORDS) return "keywords_many";
  }
  if ([...d.note].length > MAX_NOTE) return "note_long";
  return null;
}

/** Keywords only travel when the detector for them is chosen. */
export function dlpBody(d: DlpDraft): DlpRuleBody {
  const b: DlpRuleBody = { scope: d.scope, target_id: d.target_id, direction: d.direction, detectors: d.detectors, action: d.action };
  if (d.detectors.includes(KEYWORDS_DETECTOR)) b.keywords = splitKeywords(d.keywords);
  if (d.note.trim()) b.note = d.note.trim();
  return b;
}

export const toggleDetector = (list: string[], id: string): string[] => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);

/** Labels of the detectors of a rule (an unknown id shows as it is). */
export function detectorLabels(ids: string[], all: DlpDetector[]): string[] {
  const label = new Map(all.map((d) => [d.id, d.label]));
  return ids.map((i) => label.get(i) ?? i);
}

/** The id the offices API uses for the whole company's office. */
export const GENERAL_OFFICE_ID = "general";
/** The department whose rules come down to a connection ("" or missing = the whole company, i.e. General). */
export const connectionOfficeId = (officeId: string | undefined | null): string => officeId || GENERAL_OFFICE_ID;

/** The rules of one connection or one agent out of the whole list (only people who may change rules get the whole list). */
export const rulesOfTarget = (all: DlpRule[], scope: DlpScope, targetId: string): DlpRule[] => all.filter((r) => r.scope === scope && r.target_id === targetId);

/** The department an agent works in: its base office when the directory says it, else the first office that lists it. */
export function agentDepartment(baseOfficeId: string | undefined, offices: { id: string; agents?: string[] }[], agentId: string): string {
  if (baseOfficeId) return baseOfficeId;
  return offices.find((o) => (o.agents ?? []).includes(agentId))?.id ?? "";
}

/** The department rules that come down to a target: its own office's rules and the inherited ones, no repeats. */
export function departmentRules(view: { own: DlpRule[]; inherited: DlpRule[] } | null): DlpRule[] {
  if (!view) return [];
  const seen = new Set<string>();
  return [...view.inherited, ...view.own].filter((r) => (seen.has(r.id) ? false : (seen.add(r.id), true)));
}

/** Own rules, newest first. */
export const newestFirst = (rules: DlpRule[]): DlpRule[] => [...rules].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
