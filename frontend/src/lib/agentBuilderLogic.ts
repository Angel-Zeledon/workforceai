/**
 * Pure helpers of "Crear un agente" and of the importer from other platforms (backend/internal/agentbuilder, agentimport,
 * backend/internal/api/agent_builder.go). No React, no network. The server decides everything (what the department allows,
 * who may create, what an import may carry); these helpers only phrase it: every code becomes a catalog key, never raw text.
 */

export const STEPS = ["what", "examples", "sources", "tools", "autonomy", "who", "review"] as const;
export type Step = (typeof STEPS)[number];

export const LEVELS = ["suggest", "approve_each", "rules", "autonomous"] as const;
export type Level = (typeof LEVELS)[number];

export type DraftStatus = "draft" | "proposed" | "rejected" | "created";
export type RiskClass = "READ" | "DRAFT" | "WRITE" | "DESTRUCTIVE";

export interface ToolRef { connection_id: string; capability: string }
export interface Tool extends ToolRef { provider: string; label: string; class: RiskClass }
export interface Folder { id: string; name: string }
export interface Audience { mode: "department" | "people"; people?: string[] }
export interface Spec {
  name: string; title: string; purpose: string; instructions: string; starters: string[]; folders: string[]; tools: ToolRef[];
  level: string; audience: Audience; template_id: string;
}
export interface Problem { code: string; field?: string; ref?: string }
export interface Finding { code: string; severity: "block" | "warn"; field: string }
export interface Unmapped { code: string; field?: string; detail?: string }
export interface ProposedConnection { name: string; source: string; host?: string; method?: string; risk: string; status: string }
export interface Knowledge { name: string; done: boolean }

export interface Draft {
  id: string; office_id: string; office_name?: string; spec: Spec; origin: string; status: DraftStatus;
  knowledge: Knowledge[]; proposed_connections: ProposedConnection[]; unmapped: Unmapped[]; findings: Finding[];
  created_by: string; proposed_by?: string; note?: string; agent_id?: string; previews: number;
  problems: Problem[]; blocked: boolean; can_edit: boolean; can_propose: boolean; can_finish: boolean; can_decide: boolean;
}
export interface BuilderOffice { id: string; name: string; leads: boolean }
export interface Options {
  tools: Tool[]; folders: Folder[]; ceiling: { max_level: string; default_level: string };
  templates: { id: string; title: { es: string; en: string; pt: string } }[];
  limits: Record<string, number>;
}
export interface ImportResult { format: string; drafts: Draft[]; unmapped: Unmapped[] }

export const EMPTY_SPEC: Spec = {
  name: "", title: "", purpose: "", instructions: "", starters: [], folders: [], tools: [], level: "", audience: { mode: "department" }, template_id: "",
};

/** The spec a form starts with (a copy: the caller edits it). */
export const blankSpec = (): Spec => ({ ...EMPTY_SPEC, starters: [], folders: [], tools: [], audience: { mode: "department" } });

// ---- steps ----

export const stepIndex = (s: Step): number => STEPS.indexOf(s);
export const nextStep = (s: Step): Step => STEPS[Math.min(STEPS.length - 1, stepIndex(s) + 1)];
export const prevStep = (s: Step): Step => STEPS[Math.max(0, stepIndex(s) - 1)];

/** Hints of the step, before the server says anything: the keys of what is still missing (the server has the last word). */
export function stepMissing(step: Step, spec: Spec): string[] {
  const out: string[] = [];
  if (step === "what") {
    if (!spec.name.trim()) out.push("builder.code.name_required");
    if (!spec.purpose.trim()) out.push("builder.code.purpose_required");
    if (!spec.instructions.trim()) out.push("builder.code.instructions_required");
  }
  return out;
}

/** The first step with something missing (the one the review sends the person back to). */
export function firstIncomplete(spec: Spec): Step | null {
  for (const s of STEPS) if (stepMissing(s, spec).length > 0) return s;
  return null;
}

// ---- tools and levels ----

export const classKey = (c: string): string => `builder.class.${c === "READ" || c === "DRAFT" || c === "WRITE" ? c : "DESTRUCTIVE"}`;
export const isElevated = (c: string): boolean => c !== "READ" && c !== "DRAFT";

/** Tools grouped by what they do, reads first: what a leader chooses among. */
export function toolGroups(tools: readonly Tool[]): { cls: RiskClass; tools: Tool[] }[] {
  const order: RiskClass[] = ["READ", "DRAFT", "WRITE"];
  return order.map((cls) => ({ cls, tools: tools.filter((t) => t.class === cls) })).filter((g) => g.tools.length > 0);
}

export const toolKey = (t: ToolRef): string => `${t.connection_id}|${t.capability}`;
export const hasTool = (spec: Spec, t: ToolRef): boolean => spec.tools.some((x) => toolKey(x) === toolKey(t));
export function toggleTool(spec: Spec, t: ToolRef): Spec {
  return { ...spec, tools: hasTool(spec, t) ? spec.tools.filter((x) => toolKey(x) !== toolKey(t)) : [...spec.tools, { connection_id: t.connection_id, capability: t.capability }] };
}

const RANK: Record<string, number> = { suggest: 1, approve_each: 2, rules: 3, autonomous: 4 };
/** The levels a draft may ask for: up to the ceiling of the department ("approve_each" when it sets none). */
export function levelsUpTo(max: string | undefined): Level[] {
  const cap = RANK[max ?? ""] ?? RANK.approve_each;
  return LEVELS.filter((l) => RANK[l] <= cap);
}
export const levelKey = (l: string): string => `builder.level.${l === "" ? "default" : l}`;

// ---- examples and folders ----

export function setStarter(spec: Spec, i: number, text: string, max = 8): Spec {
  const s = [...spec.starters];
  if (i >= s.length) { if (s.length < max) s.push(text); } else s[i] = text;
  return { ...spec, starters: s };
}
export const removeStarter = (spec: Spec, i: number): Spec => ({ ...spec, starters: spec.starters.filter((_, j) => j !== i) });
export function toggleFolder(spec: Spec, id: string): Spec {
  return { ...spec, folders: spec.folders.includes(id) ? spec.folders.filter((f) => f !== id) : [...spec.folders, id] };
}
export function togglePerson(spec: Spec, id: string): Spec {
  const cur = spec.audience.people ?? [];
  return { ...spec, audience: { mode: "people", people: cur.includes(id) ? cur.filter((p) => p !== id) : [...cur, id] } };
}

// ---- codes -> keys (never raw text) ----

const KNOWN_CODES = new Set([
  "name_required", "purpose_required", "instructions_required", "too_long", "too_many", "tool_not_allowed", "tool_destructive", "tool_needs_leader",
  "level_invalid", "level_above_ceiling", "folder_not_allowed", "audience_invalid", "person_not_in_department", "template_unknown", "unsafe_text",
  "self_approval", "not_leader", "not_yours", "bad_status", "preview_limit", "office_unknown", "unavailable",
  "file_too_large", "file_empty", "file_malformed", "format_unknown", "too_many_agents",
]);
/** The sentence key of a code of the builder or of the importer. */
export const codeKey = (code: string | undefined): string => `builder.code.${KNOWN_CODES.has(code ?? "") ? code : "other"}`;
export const problemKeys = (ps: readonly Problem[] | undefined): string[] => [...new Set((ps ?? []).map((p) => codeKey(p.code)))];

/** The message key of a failed call: by the server's code, then by the status; never the text of the error. */
export function errKey(err: unknown): string {
  const e = err as { status?: number; code?: string } | null;
  if (e?.code && KNOWN_CODES.has(e.code)) return codeKey(e.code);
  if (e?.status === 403) return "builder.code.forbidden";
  if (e?.status === 404) return "builder.code.notfound";
  if (e?.status === 413) return codeKey("file_too_large");
  return "builder.code.other";
}

const KNOWN_FINDINGS = new Set(["override_instructions", "enable_tool", "bypass_approval", "raise_autonomy", "exfiltrate", "reveal_prompt", "hidden_markup", "hidden_chars", "external_url", "encoded_blob", "persona_switch"]);
export const findingKey = (code: string): string => `builder.finding.${KNOWN_FINDINGS.has(code) ? code : "other"}`;
export const blockingFindings = (fs: readonly Finding[] | undefined): Finding[] => (fs ?? []).filter((f) => f.severity === "block");

const KNOWN_UNMAPPED = new Set([
  "builtin_not_available", "model_ignored", "autonomy_ignored", "sharing_ignored", "topics_not_supported", "instructions_truncated", "truncated", "starters_dropped",
  "knowledge_dropped", "operations_dropped", "agent_file_separate", "source_by_permission", "tools_not_enabled", "field_ignored",
]);
export const unmappedKey = (code: string): string => `builder.unmapped.${KNOWN_UNMAPPED.has(code) ? code : "other"}`;
/** The report of an import, one line per kind (never a line per repeat). */
export function unmappedLines(us: readonly Unmapped[] | undefined): { code: string; key: string; count: number }[] {
  const m = new Map<string, number>();
  for (const u of us ?? []) m.set(u.code, (m.get(u.code) ?? 0) + 1);
  return [...m].map(([code, count]) => ({ code, key: unmappedKey(code), count }));
}

export function statusKey(s: DraftStatus): string { return `builder.status.${s}`; }
export type Tone = "good" | "mixed" | "bad" | "plain";
export const statusTone = (s: DraftStatus): Tone => (s === "created" ? "good" : s === "proposed" ? "mixed" : s === "rejected" ? "bad" : "plain");

export const knowledgeProgress = (d: Pick<Draft, "knowledge">): { done: number; total: number } =>
  ({ done: d.knowledge.filter((k) => k.done).length, total: d.knowledge.length });

// ---- the importer ----

export const IMPORT_FORMATS = ["auto", "custom_gpt", "copilot_studio", "m365_manifest", "prompts"] as const;
export type ImportFormat = (typeof IMPORT_FORMATS)[number];
export const IMPORT_MAX_BYTES = 2 * 1024 * 1024;
export const IMPORT_MAX_AGENTS = 100;

/** A guess of the format from the name of the file (the server detects it again from the content). */
export function formatFromName(name: string): ImportFormat {
  const n = name.toLowerCase();
  if (/manifest/.test(n)) return "m365_manifest";
  if (/\.(csv|md|markdown|txt)$/.test(n) || /gem|prompt/.test(n)) return "prompts";
  if (/\.ya?ml$/.test(n)) return "copilot_studio";
  return "auto";
}

/** Checked before sending: a file that cannot be sent says why in a sentence. */
export function importFileProblem(f: { name: string; size: number }): string | null {
  if (f.size === 0) return codeKey("file_empty");
  if (f.size > IMPORT_MAX_BYTES) return codeKey("file_too_large");
  if (!/\.(json|csv|md|markdown|txt|ya?ml)$/i.test(f.name)) return "builder.import.type";
  return null;
}

/** The query of an import request. */
export const importQuery = (officeId: string, format: ImportFormat): string =>
  `office_id=${encodeURIComponent(officeId)}&format=${encodeURIComponent(format === "auto" ? "" : format)}`;
