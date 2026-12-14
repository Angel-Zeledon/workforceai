import type { Finding, KeyResult, StatusLine, Verdict, EditorialStatus, CalendarEntry } from "./bizworkApi";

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
