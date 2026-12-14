import { API_URL } from "./config";
import { authFetch } from "./session";
import { ApiError } from "./api";
import type { FinReportAnswer } from "./finReportLogic";

/** POST /finance/report (multipart). Contract: backend/internal/api/finreport.go. Stateless: nothing is stored. */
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
