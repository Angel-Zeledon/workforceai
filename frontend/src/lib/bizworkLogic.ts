import type { VoiceCheck, Finding, KeyResult, StatusLine, Verdict, EditorialStatus, CalendarEntry } from "./bizworkApi";

/** Pure helpers of the Marketing and Dirección screens. Every text is an i18n key (bizwork.*). */

const VERDICT_KEY: Record<Verdict, string> = {
  supported: "bizwork.verdict.supported", unsupported: "bizwork.verdict.unsupported", expired: "bizwork.verdict.expired",
  needs_legal: "bizwork.verdict.needsLegal", pending_approval: "bizwork.verdict.pending", market_not_covered: "bizwork.verdict.market",
};
export function verdictKey(v: string): string { return VERDICT_KEY[v as Verdict] ?? "bizwork.verdict.unsupported"; }

/** Blocking findings first, then the supported ones; the order inside each group is kept. */
export function sortFindings(l: Finding[]): Finding[] {
  return [...l].sort((a, b) => Number(b.blocking) - Number(a.blocking));
}

/** True when a piece may go to approval: every claim it makes has a valid, approved, supported claim behind. */
export function readyForApproval(blocking: number, checked: number): boolean { return checked >= 0 && blocking === 0; }

const RAG_KEY: Record<string, string> = { green: "bizwork.rag.green", amber: "bizwork.rag.amber", red: "bizwork.rag.red", done: "bizwork.rag.done" };
export function ragKey(l: string): string { return RAG_KEY[l] ?? "bizwork.rag.green"; }

const ORDER: Record<string, number> = { red: 0, amber: 1, green: 2, done: 3 };
export function sortLines(l: StatusLine[]): StatusLine[] { return [...l].sort((a, b) => (ORDER[a.light] ?? 9) - (ORDER[b.light] ?? 9)); }

const STATUS_KEY: Record<EditorialStatus, string> = {
  idea: "bizwork.edit.idea", borrador: "bizwork.edit.draft", revision: "bizwork.edit.review", aprobado: "bizwork.edit.approved", publicado: "bizwork.edit.published", retirado: "bizwork.edit.withdrawn",
};
export function editorialKey(s: string): string { return STATUS_KEY[s as EditorialStatus] ?? STATUS_KEY.idea; }

const NEXT: Record<string, EditorialStatus[]> = {
  idea: ["borrador"], borrador: ["revision"], revision: ["aprobado", "borrador"], aprobado: ["publicado", "revision"], publicado: ["retirado"], retirado: ["borrador"],
};
/** The states a piece may move to from its current one (the server enforces the same graph). */
export function nextStates(s: string): EditorialStatus[] { return NEXT[s] ?? []; }

/** Entries grouped by date, dates ascending; an embargoed piece is marked so the screen can show the lock. */
export function groupByDate(entries: CalendarEntry[]): { date: string; entries: CalendarEntry[] }[] {
  const m = new Map<string, CalendarEntry[]>();
  for (const e of entries) m.set(e.date, [...(m.get(e.date) ?? []), e]);
  return [...m.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([date, es]) => ({ date, entries: es }));
}

/** A key result whose data source the person cannot read shows no number (the server blanks it). */
export function krProgressLabel(k: Pick<KeyResult, "progress" | "value_hidden">): string {
  if (k.value_hidden || k.progress < 0) return "—";
  return `${Math.round(k.progress * 100)} %`;
}

const CONF_KEY: Record<string, string> = { green: "bizwork.conf.green", yellow: "bizwork.conf.yellow", red: "bizwork.conf.red" };
export function confidenceKey(c: string | undefined): string { return c ? CONF_KEY[c] ?? "bizwork.conf.none" : "bizwork.conf.none"; }

/** Comment categories and where they escalate. */
const CAT_KEY: Record<string, string> = {
  queja: "bizwork.cat.complaint", duda: "bizwork.cat.question", elogio: "bizwork.cat.praise", riesgo_legal: "bizwork.cat.legal", crisis: "bizwork.cat.crisis", spam: "bizwork.cat.spam", otro: "bizwork.cat.other",
};
export function categoryKey(c: string): string { return CAT_KEY[c] ?? CAT_KEY.otro; }
export function escalationKey(e: string | undefined): string | null { return e === "legal" ? "bizwork.esc.legal" : e === "vocero" ? "bizwork.esc.spokesperson" : null; }

// ---- which sections a department sees ----

export type WorkSection = "claims" | "voice" | "editorial" | "ai" | "comments" | "agreements" | "okr" | "portfolio" | "board" | "budget"
  | "close" | "fpa" | "suppliers" | "contracts" | "quotes" | "spend" | "bands" | "nom035" | "hraccess" | "pld" | "repse";

const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const MARKETING = ["marketing", "mercadotecnia", "comunicacion", "comunicaciones", "prensa", "relaciones publicas", "brand", "marca", "communications", "comunicacao"];
const DIRECTION = ["direccion", "direction", "pmo", "proyectos", "estrategia", "strategy", "gerencia general", "direcao", "diretoria"];

export type DeptKind = "finance" | "procurement" | "hr" | "legal";
/** Which of the specialised departments an office is, from its name (the server decides what each person may read). */
export function deptKind(name: string, general: boolean): DeptKind | null {
  if (general) return null;
  const n = fold(name);
  if (/(compras|procurement|abastecimiento|purchasing|suprimentos|adquisiciones)/.test(n)) return "procurement";
  if (/(finanzas|finance|contabilidad|accounting|financas|contabilidade|tesoreria|fp&a)/.test(n)) return "finance";
  if (/(\brr\.?\s?hh\.?|recursos humanos|human resources|\bhr\b|\bpeople\b|\brh\b|talento|talent)/.test(n)) return "hr";
  if (/(legal|juridic|cumplimiento|compliance|juridico)/.test(n)) return "legal";
  return null;
}

/** What a department's «Trabajo» tab offers: Marketing/Comunicación gets the content tools, Dirección/PMO the management
 *  ones, the rest of the departments agreements, objectives and the budget capture. The server still decides what is read. */
export function workSections(officeName: string, general: boolean): WorkSection[] {
  const n = fold(officeName);
  switch (deptKind(officeName, general)) {
    case "finance": return ["close", "fpa", "agreements", "okr", "budget"];
    case "procurement": return ["suppliers", "contracts", "quotes", "spend", "agreements", "okr", "budget"];
    case "hr": return ["bands", "nom035", "hraccess", "agreements", "okr", "budget"];
    case "legal": return ["pld", "repse", "agreements", "okr", "budget"];
  }
  if (!general && MARKETING.some((w) => n.includes(w))) return ["editorial", "claims", "voice", "ai", "comments", "agreements", "okr", "budget"];
  if (general || DIRECTION.some((w) => n.includes(w))) return ["okr", "portfolio", "agreements", "board", "budget"];
  return ["agreements", "okr", "budget"];
}

// ---- calendar ----

const pad2 = (n: number) => String(n).padStart(2, "0");
export const isoDay = (y: number, m: number, d: number) => `${y}-${pad2(m + 1)}-${pad2(d)}`;

/** The days of a month as weeks (Monday first); null fills the days of the neighbouring months. */
export function monthGrid(year: number, month: number): (string | null)[][] {
  const first = new Date(Date.UTC(year, month, 1));
  const lead = (first.getUTCDay() + 6) % 7;
  const days = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const cells: (string | null)[] = [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => isoDay(year, month, i + 1))];
  while (cells.length % 7) cells.push(null);
  const weeks: (string | null)[][] = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

/** First and last day of a month, as the calendar endpoint wants them. */
export function monthRange(year: number, month: number): [string, string] {
  return [isoDay(year, month, 1), isoDay(year, month, new Date(Date.UTC(year, month + 1, 0)).getUTCDate())];
}

/** The seven days of the week that holds `day` (Monday first). */
export function weekOf(day: string): string[] {
  const d = new Date(`${day}T00:00:00Z`);
  const mon = new Date(d.getTime() - ((d.getUTCDay() + 6) % 7) * 86400000);
  return Array.from({ length: 7 }, (_, i) => new Date(mon.getTime() + i * 86400000).toISOString().slice(0, 10));
}

// ---- forms ----

/** One item per line, trimmed, empty lines out. */
export const splitLines = (s: string): string[] => s.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);

/** A number typed by a person («1,250.50», «1 250,5», «$300»), or null when the cell is empty or is not a number. */
export function parseAmount(raw: string): number | null {
  let s = raw.replace(/[^\d.,-]/g, "");
  if (!s || s === "-") return null;
  const lc = s.lastIndexOf(","), ld = s.lastIndexOf(".");
  if (lc > -1 && ld > -1) s = lc > ld ? s.replace(/\./g, "").replace(",", ".") : s.replace(/,/g, "");
  else if (lc > -1) s = /,\d{1,2}$/.test(s) ? s.replace(",", ".") : s.replace(/,/g, "");
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

export const lineTotal = (months: (number | null)[]): number => months.reduce<number>((a, m) => a + (m ?? 0), 0);

/** The sum checks the server will also make, so the person sees the problem before saving. */
export function sheetIssues(lines: { months: (number | null)[]; total?: number | null }[]): { line: number; kind: "line_total" | "negative" | "no_lines" }[] {
  if (!lines.length) return [{ line: 0, kind: "no_lines" }];
  const out: { line: number; kind: "line_total" | "negative" | "no_lines" }[] = [];
  lines.forEach((l, i) => {
    if (l.months.some((m) => m != null && m < 0)) out.push({ line: i + 1, kind: "negative" });
    if (l.total != null && Math.abs(l.total - lineTotal(l.months)) > 0.005) out.push({ line: i + 1, kind: "line_total" });
  });
  return out;
}

export function money(n: number, locale = "es-MX"): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(n);
}

/** Today in YYYY-MM-DD (the server resolves relative dates; this is only the default of the date fields). */
export const today = (d = new Date()): string => d.toISOString().slice(0, 10);

/** Which argument of a voice-test line is the channel (shown by its name, not by its code); none for the other lines. */
const VOICE_CHANNEL_ARG: Record<string, number> = { length: 1, emoji: 0, exclamation: 1, formality_usted: 0, formality_tu: 0 };
export const voiceCode = (c: Pick<VoiceCheck, "code" | "rule">): string => c.code || c.rule;
export function voiceArgs(c: Pick<VoiceCheck, "code" | "rule" | "args">, channelName: (ch: string) => string): string[] {
  const args = [...(c.args ?? [])];
  const i = VOICE_CHANNEL_ARG[voiceCode(c)];
  if (i !== undefined && args[i] !== undefined) args[i] = channelName(args[i]);
  return args;
}
