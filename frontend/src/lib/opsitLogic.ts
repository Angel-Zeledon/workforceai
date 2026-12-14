/** Pure logic of Operations and IT (tests: opsitLogic.test.mjs). The server decides who may see and do what
 *  (backend/internal/opsit); this file names departments, orders lists and picks the i18n key of what to say (the words live
 *  in lib/i18n/{es,en,pt}.json under «oi.*»). */

export type Tone = "ok" | "warn" | "bad" | "mute";

/** Departments whose «Mi departamento» gets the Operations tab / the IT tab. By name, like Legal and RR. HH. */
const OPS = /(^|\s)(operaci[oó]n(es)?|opera[cç][oõ]es|operations|log[ií]stica|logistics|log[ií]stic[ao]|almac[eé]n|armaz[eé]m|warehouse|manufactura|manufacturing|producci[oó]n|produ[cç][aã]o|production|mantenimiento|manuten[cç][aã]o|maintenance|cadena de suministro|supply chain|comercio exterior|aduana)(\s|$|[›>])/i;
const IT = /(^|\s)(ti|it|tecnolog[ií]a|tecnologia|sistemas|inform[aá]tica|infraestructura|infrastructure|mesa de ayuda|help ?desk|service ?desk|tecnologia da informa[cç][aã]o)(\s|$|[›>])/i;

export const isOperationsOffice = (name: string): boolean => OPS.test(name.trim());
export const isItOffice = (name: string): boolean => IT.test(name.trim());

/** The department of the person for the field view: where a capture goes. */
export interface FieldAction { id: "count" | "delivery" | "label" | "notice" | "ticket" | "procedure"; cap?: string; photo: boolean; voice: boolean }
export const FIELD_ACTIONS: FieldAction[] = [
  { id: "count", cap: "count_sheet", photo: true, voice: false },
  { id: "delivery", cap: "delivery_note", photo: true, voice: false },
  { id: "label", cap: "label", photo: true, voice: false },
  { id: "notice", cap: "maintenance", photo: true, voice: true },
  { id: "ticket", photo: false, voice: true },
  { id: "procedure", photo: false, voice: false },
];

export interface Finding { field?: string; level: "error" | "warn" | "info"; code: string; detail?: string }

const FINDING_CODES = ["missing", "not_number", "bad_date", "bad_option", "supply_over_capacity", "stockout", "below_target", "coverage_days",
  "adjustment_without_owner", "no_lines", "bad_lines", "difference", "unreadable_lines", "anomaly", "accuracy", "bad_rfc", "generic_rfc", "bad_cp",
  "departure_past", "bad_distance", "bad_year", "bad_plate", "no_goods", "bad_sat_key", "missing_description", "bad_quantity", "bad_unit_key",
  "bad_weight", "hazmat_without_key", "hazmat_confirm", "weight_mismatch", "goods_count", "verification_only", "doc_missing", "bad_currency",
  "invoice_total_mismatch", "qty_mismatch", "origin_mismatch", "bad_hs", "hs_confirm"];
export const findingKey = (code: string): string => (FINDING_CODES.includes(code) ? `oi.f.${code}` : "oi.f.other");

const LEVEL = { error: 0, warn: 1, info: 2 } as const;
export const orderFindings = (fs: Finding[]): Finding[] => [...fs].map((f, i) => ({ f, i })).sort((a, b) => LEVEL[a.f.level] - LEVEL[b.f.level] || a.i - b.i).map((x) => x.f);
export const canClose = (fs: Finding[]): boolean => !fs.some((f) => f.level === "error");

export const FLAG_CODES = ["unreadable", "not_number", "negative", "outlier"];
export const warningKey = (code: string): string => `oi.w.${code}`;

/** A confirmation needs: every doubtful cell acknowledged, and the warning (not a count sheet) acknowledged. */
export function confirmNeeds(c: { flags?: unknown[]; warnings?: string[] }, ackFlags: boolean, ackWarn: boolean): "flags" | "warning" | null {
  if ((c.flags?.length ?? 0) > 0 && !ackFlags) return "flags";
  if ((c.warnings?.length ?? 0) > 0 && !ackWarn) return "warning";
  return null;
}

/** SLA tone of a ticket: stopped (waiting for the asker), breached, close (less than an hour left), fine. */
export interface SlaView { stopped: boolean; resolve_breached: boolean; respond_breached: boolean; resolve_due?: string; minutes_left?: number }
export function slaTone(s: SlaView | undefined): Tone {
  if (!s) return "mute";
  if (s.stopped) return "mute";
  if (s.resolve_breached || s.respond_breached) return "bad";
  if (s.minutes_left !== undefined && s.minutes_left < 60) return "warn";
  return "ok";
}

export const priorityKey = (p: string): string => (["p1", "p2", "p3", "p4"].includes(p) ? `oi.prio.${p}` : "oi.prio.p3");
export const ticketStatusKey = (s: string): string => (["open", "in_progress", "waiting_requester", "resolved", "closed"].includes(s) ? `oi.ts.${s}` : "oi.ts.open");

/** The state of a document's validity: what to draw. */
export const validityTone = (state: string): Tone => (state === "current" ? "ok" : state === "expiring" ? "warn" : state === "expired" ? "bad" : "mute");
export const validityKey = (state: string): string => (["current", "expiring", "expired", "none"].includes(state) ? `oi.v.${state}` : "oi.v.none");

export const accessStatusKey = (s: string): string => (["pending_approval", "approved", "rejected", "completed", "cancelled"].includes(s) ? `oi.as.${s}` : "oi.as.pending_approval");
export const accessKindKey = (k: string): string => (["joiner", "mover", "leaver", "extra"].includes(k) ? `oi.ak.${k}` : "oi.ak.extra");
export const warningItemKey = (w: string): string => (["critical", "broad", "no_expiry", "conflict"].includes(w) ? `oi.iw.${w}` : "oi.iw.other");

export const completenessKey = (code: string): string => `oi.c.${code}`;
export const rfcStatusKey = (s: string): string => (["draft", "submitted", "approved", "rejected", "implemented", "failed"].includes(s) ? `oi.rs.${s}` : "oi.rs.draft");

export const metricKey = (k: string): string => `oi.m.${k}`;
/** Is the change from the baseline an improvement? null when neutral or unchanged. */
export function metricTrend(m: { value: number; baseline: number; good?: string }): "better" | "worse" | null {
  if (!m.good || m.value === m.baseline) return null;
  const up = m.value > m.baseline;
  return (m.good === "up") === up ? "better" : "worse";
}
export function metricText(m: { value: number; unit: string }, locale: string): string {
  const f = (n: number, o?: Intl.NumberFormatOptions) => new Intl.NumberFormat(locale, o).format(n);
  switch (m.unit) {
    case "pct": return `${f(Math.round(m.value))} %`;
    case "minutes": return `${f(Math.round(m.value))} min`;
    case "hours": return `${f(Math.round(m.value * 10) / 10)} h`;
    case "money": return f(m.value, { maximumFractionDigits: 0 });
    default: return f(Math.round(m.value));
  }
}

/** Form values from the inputs: empty strings are dropped. */
export const cleanValues = (v: Record<string, string>): Record<string, string> => Object.fromEntries(Object.entries(v).filter(([, x]) => x.trim() !== ""));

/** The CSV rows of a pasted table (tab or semicolon or comma) for the guided forms with lines. */
export function parseRows(text: string): string[][] {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return [];
  const sep = lines[0].includes("\t") ? "\t" : lines[0].includes(";") ? ";" : ",";
  return lines.map((l) => l.split(sep).map((c) => c.trim()));
}
