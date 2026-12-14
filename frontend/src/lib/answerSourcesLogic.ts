/**
 * Exact sources, review signals, the visible method of a sheet and the plain-language trace («Qué hizo»).
 * Pure helpers: no React, no network. The backend decides everything (what was read, where a figure sits, whether it is
 * backed); this only turns it into words and links. Texts always come from i18n keys, never from a technical code.
 */

export interface PlaceSource {
  file_id?: string; path?: string; version?: number;
  page?: number; slide?: number; sheet?: string; range?: string; cell?: string; from_ocr?: boolean;
  formula?: string; title?: string;
}

export type SignalStatus = "sourced" | "calculated" | "unsupported";

export interface ReviewSignal {
  value: string; label?: string; status: SignalStatus | string; where?: string; method?: string; source?: PlaceSource | null; reason?: string;
}

export interface ReviewSignals { items: ReviewSignal[]; sourced: number; calculated: number; unsupported: number; banner: boolean }

/** What the viewer shows of a place of a file, in the words of the person: a page, a cell of a sheet, a slide. */
export type Place =
  | { kind: "page"; page: number; ocr: boolean }
  | { kind: "cell"; sheet: string; range: string }
  | { kind: "slide"; slide: number }
  | { kind: "file" };

export function placeOf(s: PlaceSource | null | undefined): Place {
  if (!s) return { kind: "file" };
  if (s.page && s.page > 0) return { kind: "page", page: s.page, ocr: !!s.from_ocr };
  if (s.slide && s.slide > 0) return { kind: "slide", slide: s.slide };
  const range = (s.range || s.cell || "").trim();
  if (s.sheet && range) return { kind: "cell", sheet: s.sheet, range };
  return { kind: "file" };
}

/** i18n key and params of the place («página 7», «hoja Ventas · celda B12», «diapositiva 3»). */
export function placeText(p: Place): { key: string; params: Record<string, string | number> } | null {
  switch (p.kind) {
    case "page": return { key: p.ocr ? "answerSources.place.pageScan" : "answerSources.place.page", params: { page: p.page } };
    case "slide": return { key: "answerSources.place.slide", params: { slide: p.slide } };
    case "cell": return { key: p.range.includes(":") ? "answerSources.place.range" : "answerSources.place.cell", params: { sheet: p.sheet, range: p.range } };
    default: return null;
  }
}

/** The query that opens the viewer at that place; null when the source does not name a file of the drive. */
export function locatePath(s: PlaceSource | null | undefined, quote?: string): string | null {
  if (!s?.file_id) return null;
  const p = placeOf(s);
  const q = new URLSearchParams();
  if (s.version && s.version > 0) q.set("version", String(s.version));
  if (p.kind === "page") q.set("page", String(p.page));
  else if (p.kind === "slide") q.set("slide", String(p.slide));
  else if (p.kind === "cell") { q.set("sheet", p.sheet); q.set("range", p.range); }
  else return null;
  const clean = (quote ?? "").trim().slice(0, 200);
  if (clean) q.set("quote", clean);
  return `/drive/files/${encodeURIComponent(s.file_id)}/locate?${q.toString()}`;
}

/** Why a figure has no source, in words (the codes are the backend's; a code we do not know gets the generic text). */
export function reasonKey(reason: string | undefined): string {
  switch (reason) {
    case "not_seen": return "answerSources.reason.notSeen";
    case "value_mismatch": return "answerSources.reason.valueMismatch";
    case "location_mismatch": return "answerSources.reason.locationMismatch";
    case "document_expired": return "answerSources.reason.expired";
    case "no_such_place": return "answerSources.reason.noSuchPlace";
    case "":
    case undefined: return "answerSources.reason.none";
    default: return "answerSources.reason.other";
  }
}

export function signalKey(status: string): string {
  return status === "sourced" ? "reviewSignals.sourced" : status === "calculated" ? "reviewSignals.calculated" : "reviewSignals.unsupported";
}

/** Unsupported first (what to check), then calculated, then sourced; stable inside each group. */
export function sortedSignals(list: ReviewSignal[] | null | undefined): ReviewSignal[] {
  const rank = (s: string) => (s === "unsupported" ? 0 : s === "calculated" ? 1 : 2);
  return [...(list ?? [])].map((x, i) => ({ x, i })).sort((a, b) => rank(a.x.status) - rank(b.x.status) || a.i - b.i).map((e) => e.x);
}

/** "banner" when at least one figure has nothing behind it, "ok" when all stand, "none" when there is nothing to say. */
export function signalsState(sg: ReviewSignals | null | undefined): "banner" | "ok" | "none" {
  if (!sg || (sg.items ?? []).length === 0) return "none";
  return sg.banner || sg.unsupported > 0 ? "banner" : "ok";
}

/** Splits a text at the highlighted spans (character offsets, as the server counts them). */
export function highlightParts(text: string, spans: { start: number; end: number }[] | undefined): { text: string; hit: boolean }[] {
  const chars = Array.from(text);
  const ok = (spans ?? []).filter((s) => s.start >= 0 && s.end > s.start && s.end <= chars.length).sort((a, b) => a.start - b.start);
  const out: { text: string; hit: boolean }[] = [];
  let at = 0;
  for (const s of ok) {
    if (s.start < at) continue;
    if (s.start > at) out.push({ text: chars.slice(at, s.start).join(""), hit: false });
    out.push({ text: chars.slice(s.start, s.end).join(""), hit: true });
    at = s.end;
  }
  if (at < chars.length) out.push({ text: chars.slice(at).join(""), hit: false });
  return out;
}

// ---- the method of a sheet ----

export interface MethodStep { sheet: string; cell: string; label?: string; formula: string; text: string; value?: unknown; import?: boolean }
export interface SheetMethodResult { artifact_id: string; version: number; title: string; steps: MethodStep[]; truncated?: boolean; formulas: number; values: number }

export function methodDownloadPath(artifactId: string, version?: number): string {
  return `/artifacts/${encodeURIComponent(artifactId)}/export?format=xlsx${version ? `&version=${version}` : ""}`;
}

// ---- «Qué hizo» ----

export interface PlainTechnical {
  tool?: string; action?: string; risk?: string; decision?: string; provider?: string; model?: string;
  input_tokens?: number; output_tokens?: number; cost_usd?: number; latency_ms?: number; task_id?: string;
}

export interface PlainStep {
  n: number; at: string; kind: string; agent?: string; from?: string; subject?: string; what?: string; version?: number; items?: number;
  status?: string; by?: string[]; waited_ms?: number; origin: "platform" | "agent" | string;
  sourced?: number; calculated?: number; unsupported?: number; technical?: PlainTechnical | null;
}

export interface PlainTraceData { request_id: string; title: string; status: string; office_name?: string; asked_by?: string; steps: PlainStep[]; partial?: boolean }

/** i18n key and params of one step: «Leyó contrato.pdf (versión 3)», «Pidió aprobación a Marta»... */
export function stepText(s: PlainStep, agentName: (id: string) => string): { key: string; params: Record<string, string | number> } {
  const agent = s.agent ? agentName(s.agent) : "";
  const subject = (s.subject ?? "").trim();
  const base: Record<string, string | number> = { agent, subject, version: s.version ?? 0, count: s.items ?? 0, by: (s.by ?? []).join(", "), from: s.from ? agentName(s.from) : "" };
  switch (s.kind) {
    case "asked": return { key: "plainTrace.asked", params: base };
    case "assigned": return { key: subject ? "plainTrace.assignedWhy" : "plainTrace.assigned", params: base };
    case "handoff": return { key: "plainTrace.handoff", params: base };
    case "read": {
      const what = s.what === "file" ? (s.version ? "file" : "fileNoVersion") : s.what === "conn" ? "conn" : s.what === "memory" ? "memory" : "other";
      return { key: `plainTrace.read.${what}`, params: base };
    }
    case "search": return { key: s.what === "conn" ? (s.items ? "plainTrace.search.connItems" : "plainTrace.search.conn") : "plainTrace.search.other", params: base };
    case "calculate": return { key: subject ? "plainTrace.calculate" : "plainTrace.calculateGeneric", params: base };
    case "method": return { key: "plainTrace.method", params: base };
    case "approval": return { key: `plainTrace.approval.${["approved", "rejected"].includes(s.status ?? "") ? s.status : "pending"}`, params: base };
    case "send": return { key: s.status === "rejected" ? "plainTrace.sendRejected" : "plainTrace.send", params: base };
    case "write": return { key: "plainTrace.write", params: base };
    case "thought": return { key: "plainTrace.thought", params: base };
    case "blocked": return { key: "plainTrace.blocked", params: base };
    case "failed": return { key: "plainTrace.failed", params: base };
    case "answer": return { key: "plainTrace.answer", params: base };
    default: return { key: "plainTrace.other", params: base };
  }
}

/** The line under the answer step: how its figures stand ("2 con fuente · 1 calculada · 1 sin fuente"). */
export function figuresLine(s: PlainStep): { sourced: number; calculated: number; unsupported: number } | null {
  const a = s.sourced ?? 0, b = s.calculated ?? 0, c = s.unsupported ?? 0;
  return a + b + c > 0 ? { sourced: a, calculated: b, unsupported: c } : null;
}

/** Waiting time of an approval in a form a person reads: minutes below an hour, else hours. */
export function waitedText(ms: number | undefined): { unit: "min" | "h"; n: number } | null {
  if (!ms || ms < 60_000) return null;
  return ms < 3_600_000 ? { unit: "min", n: Math.round(ms / 60_000) } : { unit: "h", n: Math.round(ms / 360_000) / 10 };
}

/** Steps that carry technical detail worth a «Detalle técnico» fold. */
export function hasTechnical(s: PlainStep): boolean {
  const t = s.technical;
  return !!t && !!(t.tool || t.action || t.model || t.provider || t.input_tokens || t.output_tokens || t.latency_ms);
}
