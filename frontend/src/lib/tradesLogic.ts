/** Tesorería, Cumplimiento/Riesgos/Auditoría interna and Calidad y EHS: which departments get the tab and what each section
 *  lists, asks and offers. Contract: backend/internal/api/trades.go. The server decides who sees and does what; this only
 *  presents it. Amounts are typed in pesos and travel in cents. */

const fold = (s: string) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

export type Trade = "treasury" | "compliance" | "quality";

const TREASURY = /\b(tesorer\w*|treasur\w*|tesouraria)\b/;
const COMPLIANCE = /\b(riesgos?|auditoria interna|internal audit|auditoria|cumplimiento normativo|compliance|risk|controles? internos?|gobierno corporativo|auditoria e riscos|conformidade)\b/;
const QUALITY = /\b(calidad|quality|qualidade|seguridad e higiene|seguridad y salud|seguridad industrial|ehs|hse|sst|safety|seguranca)\b/;

/** The specialty tab a department gets, by its name (like the sales and finance tabs). «Cumplimiento» alone is Legal. */
export function tradeOf(name: string | undefined | null): Trade | null {
  const n = fold(name ?? "");
  if (TREASURY.test(n)) return "treasury";
  if (QUALITY.test(n)) return "quality";
  if (COMPLIANCE.test(n)) return "compliance";
  return null;
}

export type FieldKind = "text" | "area" | "number" | "money" | "date" | "select" | "person" | "file" | "photo" | "pick" | "check";
export interface Field {
  name: string; kind: FieldKind; required?: boolean; options?: string[];
  /** a list of another section the value is picked from (id and label) */
  from?: { path: string; key: string; label: string };
}
export interface Action {
  key: string; method?: "POST"; path: (r: Row) => string; when?: (r: Row) => boolean; fields?: Field[];
  /** how the typed values become the body */
  build?: (v: Values) => unknown; download?: boolean; lead?: boolean;
}
export interface SectionDef {
  key: string; list: string; listKey: string; title: string[]; meta: string[]; status?: string;
  create?: { path: string; fields: Field[]; build: (v: Values, office: string) => unknown };
  /** the section has its own screen for the list (scan review) or for creating (inspections) */
  custom?: "scans" | "inspections";
  actions?: Action[]; leader?: boolean; hint?: boolean;
}
export type Row = Record<string, unknown>;
export type Values = Record<string, unknown>;

const cents = (v: unknown) => Math.round(Number(String(v ?? "").replace(/[, $]/g, "")) * 100) || 0;
const str = (v: unknown) => String(v ?? "").trim();
const lines = (v: unknown) => str(v).split(/\n+/).map((x) => x.trim()).filter(Boolean);
const file64 = (v: unknown) => ((v as { data_base64?: string } | undefined)?.data_base64 ?? "");
const num = (v: unknown) => Number(v) || 0;
/** What the photo field holds: where the server kept the photo and the text it read in it (the person may edit it). */
export const photoOf = (v: unknown): { path: string; text: string; reason: string } => {
  const x = (v ?? {}) as { path?: string; text?: string; reason?: string };
  return { path: x.path ?? "", text: String(x.text ?? "").trim(), reason: x.reason ?? "" };
};
const noBody = () => ({});
const by = (id: string) => encodeURIComponent(id);
const id = (r: Row) => String(r.id ?? "");
const st = (...s: string[]) => (r: Row) => s.includes(String(r.status));

export const TREASURY_SECTIONS: SectionDef[] = [
  { key: "accounts", list: "/treasury/accounts", listKey: "accounts", title: ["alias", "bank"], meta: ["currency", "last4", "purpose"],
    create: { path: "/treasury/accounts", fields: [
      { name: "bank", kind: "text", required: true }, { name: "alias", kind: "text", required: true }, { name: "currency", kind: "select", options: ["MXN", "USD", "EUR"], required: true },
      { name: "account_ref", kind: "text", required: true }, { name: "purpose", kind: "text" },
      { name: "signer", kind: "person" }, { name: "class", kind: "select", options: ["A", "B", "C"] }, { name: "max_amount", kind: "money" }, { name: "until", kind: "date" }, { name: "source", kind: "text" },
    ], build: (v, office) => ({ office_id: office, bank: str(v.bank), alias: str(v.alias), currency: str(v.currency) || "MXN", account_ref: str(v.account_ref), purpose: str(v.purpose),
      signatories: v.signer ? [{ person_id: v.signer, class: str(v.class), unlimited: !cents(v.max_amount), max_amount: cents(v.max_amount), until: str(v.until), source: str(v.source) }] : [] }) } },
  { key: "beneficiaries", list: "/treasury/beneficiaries", listKey: "beneficiaries", title: ["name"], meta: ["bank", "currency", "last4"], status: "status",
    create: { path: "/treasury/beneficiaries", fields: [{ name: "name", kind: "text", required: true }, { name: "bank", kind: "text", required: true }, { name: "currency", kind: "select", options: ["MXN", "USD", "EUR"] }, { name: "account_ref", kind: "text", required: true }],
      build: (v, office) => ({ office_id: office, name: str(v.name), bank: str(v.bank), currency: str(v.currency) || "MXN", account_ref: str(v.account_ref) }) },
    actions: [
      { key: "verify", path: (r) => `/treasury/beneficiaries/${by(id(r))}/verify`, when: st("pending"), fields: [{ name: "contact", kind: "text", required: true }, { name: "via", kind: "select", options: ["phone", "in_person", "known_channel"] }, { name: "note", kind: "text" }],
        build: (v) => ({ contact: str(v.contact), via: str(v.via) || "phone", note: str(v.note) }) },
      { key: "block", path: (r) => `/treasury/beneficiaries/${by(id(r))}/block`, when: st("pending", "verified"), build: noBody },
    ] },
  { key: "batches", list: "/treasury/batches", listKey: "batches", title: ["name"], meta: ["currency", "total_display"], status: "status",
    create: { path: "/treasury/batches", fields: [
      { name: "name", kind: "text", required: true }, { name: "account_id", kind: "pick", required: true, from: { path: "/treasury/accounts", key: "accounts", label: "alias" } },
      { name: "beneficiary_id", kind: "pick", required: true, from: { path: "/treasury/beneficiaries", key: "beneficiaries", label: "name" } }, { name: "amount", kind: "money", required: true }, { name: "due", kind: "date" }, { name: "ref", kind: "text" },
    ], build: (v, office) => ({ office_id: office, name: str(v.name), account_id: str(v.account_id), lines: [{ beneficiary_id: str(v.beneficiary_id), amount: cents(v.amount), due: str(v.due), ref: str(v.ref) }] }) },
    actions: [
      { key: "submit", path: (r) => `/treasury/batches/${by(id(r))}/submit`, when: st("draft"), build: noBody },
      { key: "approve", path: (r) => `/treasury/batches/${by(id(r))}/approve`, when: st("submitted"), build: noBody },
      { key: "release", path: (r) => `/treasury/batches/${by(id(r))}/release`, when: st("approved"), fields: [{ name: "ref", kind: "text" }], build: (v) => ({ ref: str(v.ref) }) },
      { key: "reject", path: (r) => `/treasury/batches/${by(id(r))}/reject`, when: st("submitted", "approved"), fields: [{ name: "note", kind: "text", required: true }], build: (v) => ({ note: str(v.note) }) },
    ] },
  { key: "forecasts", list: "/treasury/forecasts", listKey: "forecasts", title: ["name"], meta: ["currency", "start"], status: "status",
    create: { path: "/treasury/forecasts", fields: [
      { name: "name", kind: "text", required: true }, { name: "currency", kind: "select", options: ["MXN", "USD", "EUR"] }, { name: "statement", kind: "file" }, { name: "opening", kind: "money" },
      { name: "ar", kind: "file" }, { name: "ap", kind: "file" }, { name: "min_buffer", kind: "money" }, { name: "assumptions", kind: "area", required: true },
    ], build: (v, office) => ({ office_id: office, name: str(v.name), currency: str(v.currency) || "MXN", statement_base64: file64(v.statement), opening: cents(v.opening), ar_base64: file64(v.ar), ap_base64: file64(v.ap),
      min_buffer: cents(v.min_buffer), assumptions: lines(v.assumptions) }) },
    actions: [
      { key: "approve", path: (r) => `/treasury/forecasts/${by(id(r))}/approve`, when: st("draft"), build: noBody, lead: true },
      { key: "export", path: (r) => `/treasury/forecasts/${by(id(r))}/export`, download: true },
    ] },
  { key: "scans", list: "/treasury/scans", listKey: "scans", title: ["created_at"], meta: ["movements"], custom: "scans",
    create: { path: "/treasury/scans", fields: [{ name: "statement", kind: "file", required: true }, { name: "round_from", kind: "money" }],
      build: (v, office) => ({ office_id: office, statement_base64: file64(v.statement), round_from: cents(v.round_from) }) } },
];

const SEV = ["low", "medium", "high", "critical"];
export const COMPLIANCE_SECTIONS: SectionDef[] = [
  { key: "risks", list: "/compliance/risks", listKey: "risks", title: ["title"], meta: ["category", "inherent_level", "residual_level", "review_by"], status: "status",
    create: { path: "/compliance/risks", fields: [
      { name: "title", kind: "text", required: true }, { name: "description", kind: "area" }, { name: "category", kind: "select", options: ["strategic", "operational", "financial", "compliance", "security", "reputational"], required: true },
      { name: "owner_id", kind: "person", required: true }, { name: "inh_l", kind: "select", options: ["1", "2", "3", "4", "5"], required: true }, { name: "inh_i", kind: "select", options: ["1", "2", "3", "4", "5"], required: true },
      { name: "res_l", kind: "select", options: ["1", "2", "3", "4", "5"], required: true }, { name: "res_i", kind: "select", options: ["1", "2", "3", "4", "5"], required: true },
      { name: "treatment", kind: "select", options: ["mitigate", "transfer", "avoid", "accept"] }, { name: "justification", kind: "text" }, { name: "review_by", kind: "date", required: true },
    ], build: (v, office) => ({ office_id: office, title: str(v.title), description: str(v.description), category: str(v.category), owner_id: str(v.owner_id), inherent: { likelihood: num(v.inh_l), impact: num(v.inh_i) },
      residual: { likelihood: num(v.res_l), impact: num(v.res_i) }, treatment: str(v.treatment) || "mitigate", justification: str(v.justification), review_by: str(v.review_by) }) },
    actions: [{ key: "accept", path: (r) => `/compliance/risks/${by(id(r))}/accept`, when: st("open", "active"), build: noBody, lead: true }] },
  { key: "controls", list: "/compliance/controls", listKey: "controls", title: ["code", "name"], meta: ["frequency", "type", "last_result"], status: "status",
    create: { path: "/compliance/controls", fields: [
      { name: "code", kind: "text", required: true }, { name: "name", kind: "text", required: true }, { name: "objective", kind: "area" }, { name: "owner_id", kind: "person", required: true },
      { name: "frequency", kind: "select", options: ["monthly", "quarterly", "semiannual", "annual"] }, { name: "type", kind: "select", options: ["preventive", "detective", "corrective"] }, { name: "key", kind: "check" },
    ], build: (v, office) => ({ office_id: office, code: str(v.code), name: str(v.name), objective: str(v.objective), owner_id: str(v.owner_id), frequency: str(v.frequency) || "quarterly", type: str(v.type) || "preventive", key: !!v.key }) } },
  { key: "tests", list: "/compliance/tests", listKey: "tests", title: ["control_id"], meta: ["period", "sample_size", "exceptions"], status: "result",
    create: { path: "/compliance/tests", fields: [
      { name: "control_id", kind: "pick", required: true, from: { path: "/compliance/controls", key: "controls", label: "name" } }, { name: "period", kind: "text", required: true },
      { name: "population", kind: "number", required: true }, { name: "sample_size", kind: "number", required: true }, { name: "exceptions", kind: "number" }, { name: "evidence", kind: "area", required: true },
      { name: "result", kind: "select", options: ["effective", "deficient"], required: true }, { name: "deficiency", kind: "text" }, { name: "conclusion", kind: "area" },
    ], build: (v) => ({ control_id: str(v.control_id), period: str(v.period), population: num(v.population), sample_size: num(v.sample_size), exceptions: num(v.exceptions), evidence: lines(v.evidence),
      result: str(v.result) || "effective", deficiency: str(v.deficiency) ? { description: str(v.deficiency), severity: "significant" } : null, conclusion: str(v.conclusion) }) } },
  { key: "audits", list: "/compliance/audits", listKey: "audits", title: ["title"], meta: ["year", "quarter", "area_office_id"], status: "status",
    create: { path: "/compliance/audits", fields: [
      { name: "title", kind: "text", required: true }, { name: "area_office_id", kind: "text", required: true }, { name: "scope", kind: "area", required: true }, { name: "year", kind: "number", required: true },
      { name: "quarter", kind: "select", options: ["1", "2", "3", "4"] }, { name: "lead_auditor_id", kind: "person", required: true },
    ], build: (v, office) => ({ office_id: office, title: str(v.title), area_office_id: str(v.area_office_id), scope: str(v.scope), year: num(v.year), quarter: num(v.quarter), lead_auditor_id: str(v.lead_auditor_id) }) },
    actions: [
      { key: "advance", path: (r) => `/compliance/audits/${by(id(r))}/advance`, when: (r) => r.status !== "closed", build: noBody },
      { key: "fieldwork", path: (r) => `/compliance/audits/${by(id(r))}/fieldwork`, when: st("fieldwork"), fields: [{ name: "note", kind: "area", required: true }], build: (v) => ({ note: str(v.note) }) },
    ] },
  { key: "findings", list: "/compliance/findings", listKey: "findings", title: ["title"], meta: ["severity", "owner_id"], status: "status",
    create: { path: "/compliance/findings", fields: [
      { name: "audit_id", kind: "pick", required: true, from: { path: "/compliance/audits", key: "audits", label: "title" } }, { name: "title", kind: "text", required: true }, { name: "condition", kind: "area", required: true },
      { name: "criteria", kind: "area", required: true }, { name: "cause", kind: "area", required: true }, { name: "effect", kind: "area", required: true }, { name: "severity", kind: "select", options: SEV, required: true }, { name: "owner_id", kind: "person", required: true },
    ], build: (v) => ({ audit_id: str(v.audit_id), title: str(v.title), condition: str(v.condition), criteria: str(v.criteria), cause: str(v.cause), effect: str(v.effect), severity: str(v.severity), owner_id: str(v.owner_id) }) },
    actions: [
      { key: "plan", path: (r) => `/compliance/findings/${by(id(r))}/plan`, when: st("open", "planned"), fields: [{ name: "text", kind: "text", required: true }, { name: "owner_id", kind: "person", required: true }, { name: "due", kind: "date", required: true }],
        build: (v) => ({ actions: [{ text: str(v.text), owner_id: str(v.owner_id), due: str(v.due) }] }) },
      { key: "followup", path: (r) => `/compliance/findings/${by(id(r))}/followup`, when: st("in_progress", "planned", "followup"), fields: [{ name: "note", kind: "area", required: true }], build: (v) => ({ note: str(v.note) }) },
      { key: "close", path: (r) => `/compliance/findings/${by(id(r))}/close`, when: (r) => r.status !== "closed", fields: [{ name: "note", kind: "area", required: true }], build: (v) => ({ note: str(v.note) }), lead: true },
    ] },
  { key: "campaigns", list: "/compliance/campaigns", listKey: "campaigns", title: ["title"], meta: ["version", "due"], status: "status",
    create: { path: "/compliance/campaigns", fields: [{ name: "title", kind: "text", required: true }, { name: "policy_ref", kind: "text", required: true }, { name: "version", kind: "text", required: true }, { name: "due", kind: "date", required: true }, { name: "audience", kind: "area", required: true }],
      build: (v, office) => ({ office_id: office, title: str(v.title), policy_ref: str(v.policy_ref), version: str(v.version), due: str(v.due), audience: lines(v.audience) }) },
    actions: [{ key: "close", path: (r) => `/compliance/campaigns/${by(id(r))}/close`, when: st("open"), build: noBody, lead: true }] },
];

export const QUALITY_SECTIONS: SectionDef[] = [
  { key: "ncs", list: "/quality/ncs", listKey: "ncs", title: ["title"], meta: ["severity", "source", "owner_id"], status: "status",
    create: { path: "/quality/ncs", fields: [
      { name: "title", kind: "text", required: true }, { name: "description", kind: "area", required: true }, { name: "source", kind: "select", options: ["internal", "customer", "supplier", "audit", "inspection"] },
      { name: "severity", kind: "select", options: ["minor", "major", "critical"], required: true }, { name: "detected_on", kind: "date", required: true }, { name: "owner_id", kind: "person", required: true }, { name: "containment", kind: "area" },
    ], build: (v, office) => ({ office_id: office, title: str(v.title), description: str(v.description), source: str(v.source) || "internal", severity: str(v.severity), detected_on: str(v.detected_on), owner_id: str(v.owner_id), containment: str(v.containment) }) },
    actions: [
      { key: "root", path: (r) => `/quality/ncs/${by(id(r))}/root-cause`, when: st("open", "analysis"), fields: [{ name: "method", kind: "select", options: ["5whys", "ishikawa", "other"] }, { name: "text", kind: "area", required: true }], build: (v) => ({ method: str(v.method) || "5whys", text: str(v.text) }) },
      { key: "plan", path: (r) => `/quality/ncs/${by(id(r))}/plan`, when: st("analysis", "actions"), fields: [{ name: "text", kind: "text", required: true }, { name: "owner_id", kind: "person", required: true }, { name: "due", kind: "date", required: true }],
        build: (v) => ({ actions: [{ text: str(v.text), owner_id: str(v.owner_id), due: str(v.due) }] }) },
      { key: "verify", path: (r) => `/quality/ncs/${by(id(r))}/verify`, when: st("verification"), fields: [{ name: "effective", kind: "check" }, { name: "note", kind: "area", required: true }], build: (v) => ({ effective: !!v.effective, note: str(v.note) }) },
    ] },
  { key: "incidents", list: "/quality/incidents", listKey: "incidents", title: ["description"], meta: ["type", "occurred_on", "location"], status: "status",
    create: { path: "/quality/incidents", fields: [
      { name: "type", kind: "select", options: ["near_miss", "accident", "unsafe_condition", "environmental"], required: true }, { name: "occurred_on", kind: "date", required: true }, { name: "location", kind: "text", required: true },
      { name: "description", kind: "area", required: true }, { name: "injured", kind: "number" }, { name: "photo", kind: "photo" },
    ], build: (v, office) => ({ office_id: office, site_office_id: "", type: str(v.type), occurred_on: str(v.occurred_on), location: str(v.location), description: str(v.description), injured: num(v.injured),
      photos: photoOf(v.photo).path ? [photoOf(v.photo).path] : [], photo_text: photoOf(v.photo).text }) },
    actions: [
      { key: "investigate", path: (r) => `/quality/incidents/${by(id(r))}/investigate`, when: st("reported", "open"), fields: [{ name: "cause", kind: "area", required: true }, { name: "learned", kind: "area", required: true }, { name: "lost_days", kind: "number" }],
        build: (v) => ({ cause: str(v.cause), learned: str(v.learned), lost_days: num(v.lost_days) }), lead: true },
      { key: "close", path: (r) => `/quality/incidents/${by(id(r))}/close`, when: st("investigated"), build: noBody, lead: true },
    ] },
  { key: "docs", list: "/quality/docs", listKey: "docs", title: ["code", "title"], meta: ["version", "valid_until", "validity"], status: "status",
    create: { path: "/quality/docs", fields: [
      { name: "code", kind: "text", required: true }, { name: "title", kind: "text", required: true }, { name: "version", kind: "text", required: true }, { name: "owner_id", kind: "person", required: true },
      { name: "effective_from", kind: "date", required: true }, { name: "valid_until", kind: "date", required: true },
    ], build: (v, office) => ({ office_id: office, code: str(v.code), title: str(v.title), version: str(v.version), owner_id: str(v.owner_id), effective_from: str(v.effective_from), valid_until: str(v.valid_until) }) },
    actions: [{ key: "approve", path: (r) => `/quality/docs/${by(id(r))}/approve`, when: st("draft"), build: noBody, lead: true }] },
  { key: "inspections", list: "/quality/inspections", listKey: "inspections", title: ["checklist", "place"], meta: ["date", "failed"], status: "result", custom: "inspections" },
  { key: "competence", list: "/quality/competence", listKey: "rows", title: ["position", "course"], meta: ["valid", "expiring", "expired", "missing"],
    create: { path: "/quality/requirements", fields: [{ name: "position", kind: "text", required: true }, { name: "course", kind: "text", required: true }, { name: "validity_months", kind: "number", required: true }, { name: "basis", kind: "text" }],
      build: (v, office) => ({ office_id: office, position: str(v.position), course: str(v.course), validity_months: num(v.validity_months), basis: str(v.basis) }) } },
];

export const SECTIONS: Record<Trade, SectionDef[]> = { treasury: TREASURY_SECTIONS, compliance: COMPLIANCE_SECTIONS, quality: QUALITY_SECTIONS };

/** The tab the department gets, in the URL: ?tab=<alias>. */
export const TRADE_TAB_WORDS: Record<Trade, string[]> = { treasury: ["treasury", "tesoreria"], compliance: ["compliance", "cumplimiento", "auditoria"], quality: ["quality", "calidad", "ehs"] };

export function resolveSection(trade: Trade, asked: string | null | undefined): string {
  const all = SECTIONS[trade];
  return all.find((s) => s.key === asked)?.key ?? all[0].key;
}

/** Pesos for display (the server keeps cents). */
export function pesos(c: unknown): string {
  const n = Number(c);
  return Number.isFinite(n) ? (n / 100).toLocaleString("es-MX", { style: "currency", currency: "MXN" }) : "";
}

/** The tone of a status badge. */
export function tone(status: string): "ok" | "warn" | "err" | "mute" | "accent" {
  if (/(closed|released|verified|effective|current|approved|done|attested|pass|clean|reviewed)/.test(status)) return "ok";
  if (/(rejected|blocked|expired|deficient|critical|obsolete|overdue|fail|escalated)/.test(status)) return "err";
  if (/(draft|pending|submitted|open|reported|planned|verification|analysis)/.test(status)) return "warn";
  return "mute";
}

/** Where a code that came back from the server is shown: never the code itself (errors.ts renders it). */
export const SECTION_KEYS = (t: Trade) => SECTIONS[t].map((s) => s.key);

// ---- Treasury: the review of unusual movements ----

export const FLAG_KINDS = ["duplicate", "non_business_day", "new_counterparty", "round_amount", "outlier"];
export const flagKindKey = (k: string): string => (FLAG_KINDS.includes(k) ? `tr.flag.${k}` : "tr.flag.other");
export const FLAG_DECISIONS = ["reviewed", "dismissed", "escalated"] as const;
export type FlagDecision = (typeof FLAG_DECISIONS)[number];
/** Reviewed needs no words; setting a flag aside or escalating it needs the reason (the server asks for it too and keeps it in the audit). */
export const flagNeedsNote = (d: string): boolean => d !== "reviewed";
export const flagReady = (d: string, note: string): boolean => (FLAG_DECISIONS as readonly string[]).includes(d) && (!flagNeedsNote(d) || note.trim().length >= 3);
export interface ScanFlag { index: number; date: string; amount: number; counterparty?: string; reference?: string; kind: string; status: string; by?: string; note?: string }
export const openFlags = (flags: ScanFlag[] | null | undefined): ScanFlag[] => (flags ?? []).filter((f) => f.status === "open");
/** Open ones first (the work), then escalated, then the rest; stable by position in the statement. */
export function sortFlags(flags: ScanFlag[] | null | undefined): ScanFlag[] {
  const rank = (s: string) => (s === "open" ? 0 : s === "escalated" ? 1 : 2);
  return [...(flags ?? [])].sort((a, b) => rank(a.status) - rank(b.status) || a.index - b.index);
}

// ---- Quality: inspections ----

export interface ChecklistItem { id?: string; text: string; critical?: boolean }
/** Checklists that come ready: the question texts are i18n ids (`tr.tpl.<key>.<n>`), written in the person's language when the checklist is created. */
export const INSPECTION_TEMPLATES: { key: string; items: { n: number; critical?: boolean }[] }[] = [
  { key: "ehs_walk", items: [{ n: 1 }, { n: 2, critical: true }, { n: 3 }, { n: 4, critical: true }, { n: 5 }] },
  { key: "forklift", items: [{ n: 1, critical: true }, { n: 2, critical: true }, { n: 3 }, { n: 4 }, { n: 5 }] },
  { key: "five_s", items: [{ n: 1 }, { n: 2 }, { n: 3 }, { n: 4 }, { n: 5 }] },
];
export function checklistFromTemplate(key: string, t: (k: string) => string): ChecklistItem[] {
  const tpl = INSPECTION_TEMPLATES.find((x) => x.key === key);
  return tpl ? tpl.items.map((i) => ({ text: t(`tr.tpl.${key}.${i.n}`), critical: !!i.critical })) : [];
}
export interface SopStep { n: number; text: string; check?: string; safety?: boolean }
/** A procedure of the company becomes a checklist: every step is a question, a step about a hazard is critical. A step's own «verify» goes in the question. */
export function checklistFromSop(steps: SopStep[] | null | undefined): ChecklistItem[] {
  return (steps ?? []).filter((s) => s.text?.trim()).slice(0, 100).map((s) => ({ text: (s.check ? `${s.text.trim()} (${s.check.trim()})` : s.text.trim()).slice(0, 300), critical: !!s.safety }));
}
/** A procedure past its review date is not offered as the base of an inspection (nor cited by an agent). */
export const sopUsable = (s: { status?: string; validity?: string }): boolean => s.status === "published" && s.validity !== "expired";
export type Answer = { result: "" | "ok" | "fail" | "na"; note: string };
export const inspectionComplete = (items: { id: string }[], a: Record<string, Answer>): boolean =>
  items.length > 0 && items.every((i) => { const x = a[i.id]; return !!x && x.result !== "" && (x.result !== "fail" || x.note.trim().length >= 3); });
export function inspectionBody(checklistId: string, place: string, date: string, items: { id: string }[], a: Record<string, Answer>, raiseNC: boolean, ownerId: string) {
  return { checklist_id: checklistId, site_office_id: "", place: place.trim(), date, answers: items.map((i) => ({ item_id: i.id, result: a[i.id]?.result ?? "", note: (a[i.id]?.note ?? "").trim() })), raise_nc: raiseNC, owner_id: raiseNC ? ownerId : "" };
}
export const inspectionFails = (items: { id: string }[], a: Record<string, Answer>): number => items.filter((i) => a[i.id]?.result === "fail").length;
