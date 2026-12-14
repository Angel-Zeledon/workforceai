import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";
import { ApiError, call } from "./api";
import type { FinMapping, FinReportAnswer, ReviewItem, ReviewPair, SavedMapping } from "./finReportLogic";

/** Contract: backend/internal/api/finreport.go. Stateless report, mappings per department, reconciliations under review. */
const enc = encodeURIComponent;

export async function postFinanceReport(form: FormData): Promise<FinReportAnswer> {
  const res = await authFetch(`${API_URL}/finance/report`, { method: "POST", body: form, cache: "no-store" });
  const text = await res.text();
  if (!res.ok) {
    let code: string | undefined;
    let parsed: unknown;
    try { parsed = JSON.parse(text); const j = parsed as { code?: unknown }; if (typeof j?.code === "string") code = j.code; } catch { /* no JSON body */ }
    throw new ApiError(`POST /finance/report -> ${res.status}`, res.status, code, parsed);
  }
  return (text ? JSON.parse(text) : {}) as FinReportAnswer;
}

export interface ReviewSummary { id: string; office_id: string; title: string; created_by: string; created_at: string; pending: number; matched: number; unmatched: number }
export interface ReviewRest extends ReviewItem { code: string; reason: string; args?: string[] }
export interface ReviewTotals { sum_a: number; sum_b: number; pending_difference: number; parts_add_up: boolean; matched: number; suggested: number; unmatched_a: number; unmatched_b: number }
export interface ReviewDetail {
  id: string; office_id: string; title: string; created_by: string; created_at: string; label_a: string; label_b: string;
  suggested: ReviewPair[]; matched: ReviewPair[]; unmatched_a: ReviewRest[]; unmatched_b: ReviewRest[]; warnings?: string[]; totals: ReviewTotals;
}
export interface DecideOutcome { confirmed: number; rejected: number; skipped?: string[] }

export const finReportApi = {
  reviews: async (office: string): Promise<ReviewSummary[]> => {
    if (MOCK) return [];
    const r = await call<{ reviews?: ReviewSummary[] }>("GET", `/finance/reviews?office=${enc(office)}`);
    return r.reviews ?? [];
  },
  review: (id: string) => call<ReviewDetail>("GET", `/finance/reviews/${enc(id)}`),
  decide: (id: string, body: { confirm: string[]; reject: string[] }) =>
    call<{ outcome: DecideOutcome; review: ReviewDetail }>("POST", `/finance/reviews/${enc(id)}/decisions`, body),
  /** The workbook again, with the decisions (in the department's template when it has one). */
  exportReview: async (id: string): Promise<Blob> => {
    const res = await authFetch(`${API_URL}/finance/reviews/${enc(id)}/export`, { cache: "no-store" });
    if (!res.ok) throw new ApiError(`GET /finance/reviews/${id}/export -> ${res.status}`, res.status);
    return res.blob();
  },
  mappings: async (office: string): Promise<SavedMapping[]> => {
    if (MOCK) return [];
    const r = await call<{ mappings?: SavedMapping[] }>("GET", `/finance/bank-mappings?office=${enc(office)}`);
    return r.mappings ?? [];
  },
  saveMapping: (office: string, account: string, role: "bank" | "ledger", mapping: FinMapping) =>
    call<SavedMapping>("PUT", `/finance/bank-mappings/${enc(account)}?office=${enc(office)}&role=${role}`, { mapping }),
  removeMapping: async (office: string, account: string, role: "bank" | "ledger"): Promise<void> => {
    await call("DELETE", `/finance/bank-mappings/${enc(account)}?office=${enc(office)}&role=${role}`);
  },
};
