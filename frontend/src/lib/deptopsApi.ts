import { ApiError, call } from "./api";

/** Finanzas, Compras, RR. HH. and Legal records. Contract: backend/internal/api/deptops.go and hr_legal_ops.go (/api/v1). */

export interface Source { kind?: string; ref: string; note?: string }
export interface CloseTask {
  id: string; period_id: string; office_id: string; title: string; code?: string; owner_id?: string; due_bd: number; due?: string; status: string;
  need_review: boolean; prepared_by?: string; reviewed_by?: string; done_at?: string; exception_note?: string; exception_due?: string; accepted_by?: string; overdue?: boolean;
}
export interface ClosePeriod {
  id: string; office_id: string; period: string; status: string; tasks: CloseTask[]; done: number; exceptions: number; open: number; overdue: number; ready_to_close: boolean;
}
export interface FpaLine {
  office_id: string; category: string; budget: number; actual: number; variance?: number; variance_pct?: number; no_budget?: boolean; unexplained?: boolean;
  explanation?: { text: string; sources: Source[]; by?: string };
}
export interface FpaReport {
  office_id: string; year: number; month: number; currency?: string; threshold_pct: number; lines: FpaLine[];
  total: { budget: number; actual: number; variance: number; variance_pct: number }; unexplained: number; hidden?: number;
}
export interface SupplierDoc { id: string; type: string; number?: string; issued?: string; expires?: string; ref?: string; status?: string; days_left?: number; inherited?: boolean }
export interface Supplier {
  id: string; office_id: string; org_supplier_id?: string; name: string; country?: string; tax_id: string; services: boolean; need_insurance: boolean; need_contract: boolean;
  blocked: boolean; blocked_reason?: string; docs: SupplierDoc[]; tax_id_check?: { status: string; valid: boolean; problems?: string[] };
  missing?: string[]; expired?: string[]; expiring?: string[]; usable: boolean;
}
export interface Reason { code: string; severity: "block" | "warn"; params?: Record<string, string> }
export interface Framework {
  id: string; office_id: string; supplier_id: string; name: string; ref?: string; categories?: string[]; ceiling: number; currency: string; from: string; to: string;
  closed?: boolean; consumed: number; remaining: number; used_pct: number; status: string; orders: number;
}
export interface Order {
  id: string; office_id: string; supplier_id: string; dept_id: string; category: string; amount: number; currency: string; date: string;
  framework_id?: string; ref?: string; status: string; warnings?: Reason[];
}
export interface OrderInput {
  office_id: string; supplier_id: string; dept_id: string; category: string; amount: number; currency: string; date: string;
  framework_id?: string; ref?: string; accept_warnings?: boolean;
}
export interface OrderResult { committed: boolean; blocked: boolean; reasons: Reason[]; order?: Order; framework?: Framework }
export interface Criterion { key: string; kind: "lower" | "higher" | "score"; weight: number }
export interface Quote { supplier_id?: string; supplier: string; source: Source; values: Record<string, number> }
export interface Comparison {
  id: string; office_id: string; title: string; currency: string; criteria: Criterion[]; quotes: Quote[]; fewer_reason?: string; status: string;
  decision?: { chosen: number; justification?: string; by: string; at: string };
  scored: { scores: number[][]; totals: number[]; eligible: boolean[]; issues: string[][]; ranking: number[]; recommended: number; sources: Source[] };
}
export interface SpendRow { dept_id: string; category: string; budget: number; committed: number; remaining: number; used_pct: number; status: string; no_budget?: boolean; currency?: string }
export interface SpendReport { office_id: string; year: number; rows: SpendRow[]; over: number }

export interface Band { id?: string; position: string; level?: string; country: string; currency: string; period: string; min: number; mid?: number; max: number; as_of: string; source: string }
export interface Nom035Result { id: string; center: string; period: string; respondents: number; levels: Record<string, Record<string, number>>; provider?: string }
export interface PldRule { country: string; activity: string; threshold_uma: number; deadline_day?: number; source?: string; confirmed?: boolean; confirmed_by?: string; confirmed_at?: string }
export interface PldSettings { uma_value: number; uma_currency: string; uma_as_of: string; uma_source: string; rules: PldRule[]; owners?: string[] }
export interface PldOp { id: string; country: string; activity: string; date: string; client: string; amount: number; currency: string; class: string }
export interface PldNotice { id: string; country: string; activity: string; month: string; due?: string; status: string; days_left?: number; overdue?: boolean; unconfirmed?: boolean; receipt?: string; op_ids?: string[] }
export interface RepseCheck { id: string; provider: string; rfc?: string; services?: string; contract_ref?: string; specialized: boolean; reg_number?: string; valid_until?: string; status: string; problems?: string[]; evidence?: string; verified_on?: string }

const q = (o: Record<string, string | number | undefined>) => {
  const p = Object.entries(o).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`);
  return p.length ? `?${p.join("&")}` : "";
};

export const deptopsApi = {
  taxId: (country: string, tax_id: string) => call<{ status: string; problems?: string[]; normalized?: string }>("POST", "/fin/tax-id/validate", { country, tax_id }),
  periods: (office = "") => call<{ periods: ClosePeriod[] }>("GET", `/deptops/close${q({ office })}`),
  openPeriod: (office_id: string, period: string) => call<ClosePeriod>("POST", "/deptops/close", { office_id, period }),
  addTask: (id: string, title: string, due_bd: number, need_review: boolean, owner_id = "") => call<CloseTask>("POST", `/deptops/close/${id}/tasks`, { title, due_bd, need_review, owner_id }),
  setStatus: (id: string, status: string, note = "", exception_due = "") => call<CloseTask>("POST", `/deptops/close/tasks/${id}/status`, { status, note, exception_due }),
  review: (id: string, approve: boolean) => call<CloseTask>("POST", `/deptops/close/tasks/${id}/review`, { approve }),
  acceptException: (id: string) => call<CloseTask>("POST", `/deptops/close/tasks/${id}/accept`),
  closePeriod: (id: string) => call<ClosePeriod>("POST", `/deptops/close/${id}/close`),
  fpa: (office: string, year: number, month: number, threshold = 0) => call<FpaReport>("GET", `/deptops/fpa${q({ office, year, month, threshold: threshold || undefined })}`),
  putActuals: (office_id: string, year: number, month: number, lines: { category: string; amount: number; source: Source }[]) => call("POST", "/deptops/fpa/actuals", { office_id, year, month, lines }),
  explain: (office_id: string, year: number, month: number, category: string, text: string, sources: Source[]) => call("POST", "/deptops/fpa/explain", { office_id, year, month, category, text, sources }),
  suppliers: (office = "") => call<{ suppliers: Supplier[] }>("GET", `/deptops/suppliers${q({ office })}`),
  orgSuppliers: () => call<{ suppliers: Supplier[] }>("GET", "/deptops/suppliers/org"),
  /** Reuses the company-wide file in a department: name, country and tax id come from it. */
  linkSupplier: (office_id: string, org_supplier_id: string) => call<Supplier>("POST", "/deptops/suppliers", { office_id, org_supplier_id }),
  saveSupplier: (s: Record<string, unknown>) => call<Supplier>("POST", "/deptops/suppliers", s),
  addDoc: (id: string, d: { type: string; number?: string; issued?: string; expires?: string; ref?: string }) => call<Supplier>("POST", `/deptops/suppliers/${id}/docs`, d),
  removeDoc: (id: string, doc: string) => call<Supplier>("DELETE", `/deptops/suppliers/${id}/docs/${doc}`),
  blockSupplier: (id: string, blocked: boolean, reason: string) => call<Supplier>("POST", `/deptops/suppliers/${id}/block`, { blocked, reason }),
  frameworks: (office = "") => call<{ frameworks: Framework[] }>("GET", `/deptops/frameworks${q({ office })}`),
  saveFramework: (f: Record<string, unknown>) => call<Framework>("POST", "/deptops/frameworks", f),
  closeFramework: (id: string) => call<Framework>("POST", `/deptops/frameworks/${id}/close`),
  orders: (office = "") => call<{ orders: Order[] }>("GET", `/deptops/orders${q({ office })}`),
  checkOrder: (o: OrderInput) => call<OrderResult>("POST", "/deptops/orders/check", o),
  /** A blocked order answers 409 with the reasons: they are returned, not thrown. */
  placeOrder: async (o: OrderInput): Promise<OrderResult> => {
    try { return await call<OrderResult>("POST", "/deptops/orders", o); } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.body && typeof e.body === "object" && "reasons" in (e.body as object)) return e.body as OrderResult;
      throw e;
    }
  },
  cancelOrder: (id: string) => call<Order>("POST", `/deptops/orders/${id}/cancel`),
  quotes: (office = "") => call<{ comparisons: Comparison[] }>("GET", `/deptops/quotes${q({ office })}`),
  createQuote: (c: Record<string, unknown>) => call<Comparison>("POST", "/deptops/quotes", c),
  decideQuote: (id: string, chosen: number, justification: string) => call<Comparison>("POST", `/deptops/quotes/${id}/decide`, { chosen, justification }),
  spend: (office: string, year: number) => call<SpendReport>("GET", `/deptops/spend${q({ office, year })}`),
  putSpendBudget: (b: { office_id: string; dept_id: string; category: string; year: number; amount: number; currency: string }) => call("PUT", "/deptops/spend/budget", b),

  hrConfidential: () => call<{ hr_confidential?: string[] }>("GET", "/hr-legal/settings"),
  setHrConfidential: (people: string[]) => call<{ people: string[] }>("PUT", "/hr-legal/settings/hr-confidential", { people }),
  bands: () => call<{ bands: Band[] }>("GET", "/hr-legal/bands"),
  saveBand: (b: Band) => call<Band>("POST", "/hr-legal/bands", b),
  checkBand: (b: { position: string; level?: string; country: string; currency: string; period: string; gross: number }) => call<{ found: boolean; status?: string; compa?: number }>("POST", "/hr-legal/bands/check", b),
  nom035: () => call<{ results: Nom035Result[] }>("GET", "/hr-legal/nom035"),
  saveNom035: (r: { center: string; period: string; respondents: number; levels: Record<string, Record<string, number>>; provider?: string }) => call<Nom035Result>("POST", "/hr-legal/nom035", r),
  pldSettings: () => call<PldSettings>("GET", "/hr-legal/pld/settings"),
  putPldSettings: (s: PldSettings) => call<PldSettings>("PUT", "/hr-legal/pld/settings", s),
  pldOps: (month = "") => call<{ operations: PldOp[] }>("GET", `/hr-legal/pld/operations${q({ month })}`),
  recordPldOp: (o: Record<string, unknown>) => call<PldOp>("POST", "/hr-legal/pld/operations", o),
  pldNotices: () => call<{ notices: PldNotice[] }>("GET", "/hr-legal/pld/notices"),
  prepareNotice: (country: string, activity: string, month: string, due = "") => call<PldNotice>("POST", "/hr-legal/pld/notices", { country, activity, month, due }),
  noticeReady: (id: string) => call<PldNotice>("POST", `/hr-legal/pld/notices/${id}/ready`),
  fileNotice: (id: string, receipt: string, filed_on: string) => call<PldNotice>("POST", `/hr-legal/pld/notices/${id}/file`, { receipt, filed_on }),
  repse: () => call<{ checks: RepseCheck[] }>("GET", "/hr-legal/repse"),
  saveRepse: (r: Record<string, unknown>) => call<RepseCheck>("POST", "/hr-legal/repse", r),
  verifyRepse: (id: string, evidence: string, on: string) => call<RepseCheck>("POST", `/hr-legal/repse/${id}/verify`, { evidence, on }),
};
