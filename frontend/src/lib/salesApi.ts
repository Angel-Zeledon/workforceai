import { call } from "./api";
import { MOCK } from "./config";
import { authFetch } from "./session";
import { API_URL } from "./config";
import type { SalesCase, SalesChange, CompRule } from "./salesLogic";
import { policyRules } from "./policyRulesApi";

/** Sales and customer service of a department. Contract: backend/internal/api/sales_service.go (every call carries the
 *  department as `office_id`; the server answers «no existe» for one the person cannot see). In mock mode the lists are
 *  empty: there is nothing to invent. */
export interface PriceList { id: string; name: string; version: number; source: string; row_count: number; active: boolean; imported_at: string; issues?: { line: number; message: string }[] }
export interface QuoteLine { sku: string; qty: number; offered_price?: number }
export interface QuotedLine extends QuoteLine {
  status: string; message: string; args?: string[]; price?: number; list_price?: number; floor?: number; discount_pct: number; total?: number; cite?: { list_name: string; version: number; line: number };
}
export interface Article { id: string; code: string; title: string; question: string; answer: string; sources: string[]; count: number; origin: string; status: string; review_by?: string }
export interface KbMiss { id: string; question: string; times: number; last_at: string }
export interface Survey { id: string; case_id: string; number: string; kind: string; score?: number; comment?: string; detractor: boolean; owner_id?: string; due_at?: string; closed_at?: string; answered_at?: string }
export interface Scores { answers: number; csat_avg?: number; nps?: number; open_detractors: number; late_detractors: number }
export interface Alert { case_id: string; number: string; clock: string; kind: "warning" | "breach"; due: string }
export interface Finding { kind: string; record_id: string; name: string; owner_id: string; detail: string; args?: string[] }
export interface Review { records: number; findings: Finding[]; changes: SalesChange[]; by_owner: Record<string, number> }
export interface FatalDate { label: string; date: string; computed: boolean; verified: boolean; note?: string }
export interface Complaint {
  id: string; file: string; authority: string; customer: string; claim: string; claimed_amount: number; notified_on: string; dates: FatalDate[];
  report_draft: string; proposal?: { amount: number; currency: string; terms: string; draft: string; legal_by?: string; finance_by?: string }; status: string; contacts: { at: string; by: string; via: string; note: string }[];
}
export interface ComplaintAlert { complaint_id: string; file: string; label: string; date: string; days_left: number; unverified: boolean }
export interface Milestone { contract_id: string; customer: string; t: number; date: string; state: "past" | "due" | "upcoming"; owner_id: string; value: number }
export interface HandoffPreset { key: string; dest: string; title: string; description: string; fields: { key: string; label: string; required: boolean }[] }
export interface DiscountRuleX { name?: string; region?: string; product?: string; customer?: string; customer_type?: string; min_term_months?: number; max_term_months?: number; discount_above: number; floor_price?: number; min_margin_pct?: number }
export interface Matrix { compensation: CompRule[]; extended: DiscountRuleX[] }
export interface SlaPolicy { calendar_id: string; targets: Record<string, { first_response_min: number; resolution_min: number }>; warn_min: number; pause_on: string[] }

const q = (o: string) => `?office_id=${encodeURIComponent(o)}`;
const body = (o: string, b: object = {}) => ({ office_id: o, ...b });
const list = async <T>(path: string): Promise<T[]> => {
  if (MOCK) return [];
  const r = await call<T[] | null>("GET", path);
  return Array.isArray(r) ? r : [];
};

/** A file the person picked, as the API takes it. */
export interface Upload { file_name: string; data_base64: string }

/** Downloads a file the server builds (the quote, the forecast, the pipeline review). Errors keep the server's words. */
async function download(path: string, b: object, fallback: string): Promise<void> {
  if (MOCK) return;
  const res = await authFetch(`${API_URL}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b), cache: "no-store" });
  if (!res.ok) { await call("POST", path, b); throw new Error("download"); } // the same call again, to raise the usual error with the server's message
  const blob = await res.blob();
  const cd = res.headers.get("Content-Disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? fallback;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

export const salesApi = {
  // price lists
  lists: (o: string) => list<PriceList>(`/sales/pricelists${q(o)}`),
  importList: (o: string, name: string, f: Upload) => call<PriceList>("POST", "/sales/pricelists", body(o, { name, ...f })),
  quote: (o: string, customer: string, lines: QuoteLine[]) => call<{ lines: QuotedLine[] }>("POST", "/sales/pricelists/quote", body(o, { customer, lines })),
  quoteFile: (o: string, customer: string, lines: QuoteLine[]) => download("/sales/pricelists/quote", body(o, { customer, lines, format: "file" }), "cotizacion.xlsx"),
  // CRM
  crmProfiles: async () => (MOCK ? { profiles: [] as { id: string; name: string }[] } : call<{ profiles: { id: string; name: string }[] }>("GET", "/sales/crm/profiles")),
  crmSettings: (o: string) => call<{ profile: string; allowed_fields: string[] }>("GET", `/sales/crm/settings${q(o)}`),
  setCrm: (o: string, profile: string, allowed: string[]) => call("PUT", "/sales/crm/settings", body(o, { profile, allowed_fields: allowed })),
  changes: (o: string, status = "") => list<SalesChange>(`/sales/crm/changes${q(o)}${status ? `&status=${status}` : ""}`),
  decide: (o: string, id: string, approve: boolean) => call<SalesChange>("POST", `/sales/crm/changes/${encodeURIComponent(id)}/decision`, body(o, { approve })),
  decideBatch: (o: string, ids: string[], approve: boolean) => call<{ results: { id: string; status: string; error?: string }[] }>("POST", "/sales/crm/changes/batch", body(o, { ids, approve })),
  review: (o: string, f: Upload, stageCold: string) => call<Review>("POST", "/sales/crm/review", body(o, { ...f, rules: { stale_stage: stageCold } })),
  reviewFile: (o: string, f: Upload) => download("/sales/crm/review", body(o, { ...f, format: "xlsx" }), "revision-pipeline.xlsx"),
  // cases
  cases: (o: string, status = "active") => list<SalesCase>(`/sales/cases${q(o)}&status=${status}`),
  openCase: (o: string, c: { customer: string; subject: string; message: string; priority: string; channel: string }) => call<SalesCase>("POST", "/sales/cases", body(o, c)),
  say: (o: string, id: string, text: string, from = "person") => call<SalesCase>("POST", `/sales/cases/${encodeURIComponent(id)}/messages`, body(o, { text, from })),
  setStatus: (o: string, id: string, status: string) => call<SalesCase>("POST", `/sales/cases/${encodeURIComponent(id)}/status`, body(o, { status })),
  assign: (o: string, id: string, owner: string) => call<SalesCase>("POST", `/sales/cases/${encodeURIComponent(id)}/assign`, body(o, { owner_id: owner })),
  human: (o: string, id: string, reason: string) => call<SalesCase>("POST", `/sales/cases/${encodeURIComponent(id)}/human`, body(o, { reason })),
  alerts: (o: string) => list<Alert>(`/sales/cases/alerts${q(o)}`),
  importCases: (o: string, f: Upload) => call<{ imported: number; rows: number }>("POST", "/sales/cases/import", body(o, f)),
  sla: (o: string) => call<{ policy: SlaPolicy; calendar: { name: string; zone: string; country?: string; hours: Record<string, string[]>; holidays: { date: string; name: string }[] } }>("GET", `/sales/sla${q(o)}`),
  saveSla: (o: string, policy: SlaPolicy) => call("PUT", "/sales/sla", body(o, { policy })),
  // surveys
  askSurvey: (o: string, caseId: string, kind: string) => call<Survey>("POST", `/sales/cases/${encodeURIComponent(caseId)}/survey`, body(o, { kind })),
  answerSurvey: (o: string, id: string, score: number, comment: string) => call<Survey>("POST", `/sales/surveys/${encodeURIComponent(id)}/answer`, body(o, { score, comment })),
  detractors: (o: string) => list<Survey>(`/sales/detractors${q(o)}`),
  closeDetractor: (o: string, id: string, note: string) => call<Survey>("POST", `/sales/detractors/${encodeURIComponent(id)}/close`, body(o, { note })),
  scores: (o: string) => call<Scores>("GET", `/sales/scores${q(o)}`),
  // knowledge base
  importTickets: (o: string, f: Upload, macros: boolean) => call<{ proposed: Article[]; tickets: number }>("POST", "/sales/kb/import", body(o, { ...f, macros })),
  articles: (o: string, status = "") => list<Article>(`/sales/kb/articles${q(o)}${status ? `&status=${status}` : ""}`),
  decideArticle: (o: string, id: string, approve: boolean, title: string, answer: string) => call<Article>("POST", `/sales/kb/articles/${encodeURIComponent(id)}/decision`, body(o, { approve, title, answer })),
  misses: (o: string) => list<KbMiss>(`/sales/kb/misses${q(o)}`),
  // returns/compensation and extended discount matrix: they live in the company rules (the server lets only who manages rules save)
  matrix: async (): Promise<Matrix> => {
    const v = await policyRules.get();
    const pr = (v.governance?.pricing ?? {}) as { compensation?: { rules?: CompRule[] }; extended?: DiscountRuleX[] };
    return { compensation: pr.compensation?.rules ?? [], extended: pr.extended ?? [] };
  },
  saveMatrix: async (m: Matrix): Promise<void> => {
    if (MOCK) return;
    const v = await policyRules.get();
    const pr = { ...(v.governance?.pricing ?? {}) } as Record<string, unknown>;
    if (m.extended.length) pr.extended = m.extended; else delete pr.extended;
    if (m.compensation.length) pr.compensation = { ...((pr.compensation as object) ?? {}), rules: m.compensation }; else delete pr.compensation;
    await call("PUT", "/policy/rules", { approval_amount_usd: v.approval_amount_usd, governance: { ...v.governance, pricing: pr } });
  },
  // handoff forms
  presets: async () => (MOCK ? [] as HandoffPreset[] : call<HandoffPreset[]>("GET", "/sales/handoffs/presets")),
  install: (o: string, keys: string[]) => call("POST", "/sales/handoffs/install", body(o, { keys })),
  // PROFECO
  complaints: (o: string) => list<Complaint>(`/sales/complaints${q(o)}`),
  complaintAlerts: (o: string) => list<ComplaintAlert>(`/sales/complaints/upcoming${q(o)}`),
  newComplaint: (o: string, c: { file: string; customer: string; claim: string; notified_on: string; claimed_amount: number }) => call<Complaint>("POST", "/sales/complaints", body(o, { ...c, report_days: 0 })),
  complaintOp: (o: string, id: string, op: string, extra: object = {}) => call<Complaint>("POST", `/sales/complaints/${encodeURIComponent(id)}/${op}`, body(o, extra)),
  // renewals and forecast
  importContracts: (o: string, f: Upload) => call<{ imported: number; issues: unknown[] }>("POST", "/sales/renewals/import", body(o, f)),
  renewals: (o: string) => list<Milestone>(`/sales/renewals/calendar${q(o)}`),
  setForecast: (o: string, categories: string[], quota: number, period: string, currency: string) => call("PUT", "/sales/forecast/config", { office_id: o, categories, quota, period, currency }),
  forecast: (o: string, f: Upload) => call<{ snapshot: { totals: Record<string, number> }; delta: Record<string, number>; categories: string[]; coverage?: number; at_risk: { name: string; owner: string; amount: number }[]; moves: unknown[] }>("POST", "/sales/forecast/load", body(o, f)),
  forecastFile: (o: string, f: Upload) => download("/sales/forecast/load", body(o, { ...f, format: "xlsx" }), "pronostico.xlsx"),
};
