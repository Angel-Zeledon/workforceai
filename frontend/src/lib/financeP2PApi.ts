import { call, ApiError } from "./api";
import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";
import { download } from "../components/admin/governanceApi";
import type { AuthorityChain, AuthorityView, ExpenseReview, MatchOutcome, Tolerances } from "./financeP2PLogic";

/** Purchase to pay. Contract: backend/internal/api/finance_p2p.go and finance_pack.go. Uploads are multipart. */
const enc = encodeURIComponent;

async function upload<T>(path: string, fd: FormData, okStatuses: number[] = []): Promise<T> {
  if (MOCK) throw new Error("mock");
  const res = await authFetch(`${API_URL}${path}`, { method: "POST", body: fd, cache: "no-store" });
  const text = await res.text();
  if (!res.ok && !okStatuses.includes(res.status)) {
    let body: unknown;
    try { body = JSON.parse(text); } catch { /* no body */ }
    const code = typeof (body as { code?: unknown })?.code === "string" ? (body as { code: string }).code : undefined;
    throw new ApiError(`POST ${path} -> ${res.status}`, res.status, code, body);
  }
  return (text ? JSON.parse(text) : {}) as T;
}

const emptyAuth: AuthorityView = { rows: [], issues: [], can_import: false, errors: 0, warnings: 0, window_days: 30 };

export const financeP2PApi = {
  authority: async (): Promise<AuthorityView> => (MOCK ? emptyAuth : call("GET", "/finance/authority")),
  preview: (file: File) => { const fd = new FormData(); fd.append("file", file, file.name); return upload<AuthorityView>("/finance/authority/preview", fd); },
  /** 422 carries the same list as the preview (the sheet has errors): it is an answer, not a failure. */
  importSheet: (file: File) => { const fd = new FormData(); fd.append("file", file, file.name); return upload<AuthorityView>("/finance/authority/import", fd, [422]); },
  rates: (rates: Record<string, number>, windowDays: number): Promise<AuthorityView> => call("PUT", "/finance/authority/rates", { rates, window_days: windowDays }),
  who: (o: { type: string; amount: number; currency: string; department: string; supplier: string }): Promise<AuthorityChain> => {
    const q = new URLSearchParams({ type: o.type, amount: String(o.amount) });
    if (o.currency) q.set("currency", o.currency);
    if (o.department) q.set("department", o.department);
    if (o.supplier) q.set("supplier", o.supplier);
    return call("GET", `/finance/authority/who?${q.toString()}`);
  },
  tolerances: (): Promise<Tolerances> => call("GET", "/finance/tolerances"),
  saveTolerances: (t: Tolerances): Promise<Tolerances> => call("PUT", "/finance/tolerances", t),
  threeWay: (f: { po: File; receipts: File[]; invoice: File; department: string; register: boolean }, exception?: string): Promise<MatchOutcome> => {
    const fd = new FormData();
    fd.append("po", f.po, f.po.name);
    f.receipts.forEach((r) => fd.append("receipt", r, r.name));
    fd.append("invoice", f.invoice, f.invoice.name);
    if (f.department) fd.append("department", f.department);
    if (f.register) fd.append("register", "true");
    if (exception !== undefined) fd.append("note", exception);
    return upload<MatchOutcome>(exception !== undefined ? "/finance/threeway/exception" : "/finance/threeway", fd);
  },
  expenses: (o: { file?: File; photos: File[]; country: string; rates: string; person: string }): Promise<ExpenseReview> => {
    const fd = new FormData();
    if (o.file) fd.append("file", o.file, o.file.name);
    o.photos.forEach((p) => fd.append("photos", p, p.name));
    fd.append("country", o.country);
    if (o.rates.trim()) fd.append("rates", o.rates.trim());
    if (o.person.trim()) fd.append("person", o.person.trim());
    return upload<ExpenseReview>("/finance/expenses/review", fd);
  },
  pack: (period: string) => download(`/finance/periods/${enc(period.trim())}/auditor-pack`, `paquete-auditor-${period.trim()}.zip`),
};
