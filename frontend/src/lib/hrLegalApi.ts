import { API_URL, MOCK } from "./config";
import { ApiError, call } from "./api";
import { authFetch } from "./session";
import type { CaseRow, Contract, Envelope, Extracted, PackStatus, PayReview } from "./hrLegalLogic";

/** «Jurídico y RR. HH.». Contract: backend/internal/api/hr_legal.go (rules in backend/internal/hrlegal). */
const empty = <T,>(v: T): Promise<T> => Promise.resolve(v);

async function form<T>(path: string, fd: FormData): Promise<T> {
  const res = await authFetch(`${API_URL}${path}`, { method: "POST", body: fd, cache: "no-store" });
  const text = await res.text();
  if (!res.ok) {
    let code: string | undefined;
    try { const j = JSON.parse(text) as { code?: unknown }; if (typeof j.code === "string") code = j.code; } catch { /* no body */ }
    throw new ApiError(`POST ${path} -> ${res.status}`, res.status, code);
  }
  return (text ? JSON.parse(text) : {}) as T;
}

export const hrLegalApi = {
  contracts: (noOwner = false) => MOCK ? empty({ contracts: [] as Contract[] }) : call<{ contracts: Contract[] }>("GET", `/hr-legal/contracts${noOwner ? "?no_owner=1" : ""}`),
  extract: (path: string) => call<{ source: string; extracted: Extracted }>("POST", "/hr-legal/contracts/extract", { path }),
  saveContract: (c: Record<string, unknown>) => call<Contract>("POST", "/hr-legal/contracts", c),
  packs: () => MOCK ? empty({ agents: [] as PackStatus[] }) : call<{ agents: PackStatus[] }>("GET", "/hr-legal/packs"),
  generatePack: (agent: string) => call("POST", `/hr-legal/packs/${encodeURIComponent(agent)}/generate`),
  signPack: (agent: string) => call("POST", `/hr-legal/packs/${encodeURIComponent(agent)}/sign`),
  deliverPack: (agent: string, to: string, date: string, note: string) => call("POST", `/hr-legal/packs/${encodeURIComponent(agent)}/deliver`, { to, date, note }),
  /** Downloads the pack as a document through the session. */
  downloadPack: async (agent: string, format: "docx" | "pdf" | "md") => {
    const res = await authFetch(`${API_URL}/hr-legal/packs/${encodeURIComponent(agent)}?format=${format}`, { cache: "no-store" });
    if (!res.ok) throw new ApiError(`GET pack -> ${res.status}`, res.status);
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url; a.download = `informacion-comite.${format}`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  },
  payrollReviews: () => call<{ reviews: PayReview[] }>("GET", "/hr-legal/payroll/reviews"),
  runPayroll: (period: string, country: string, file: File) => {
    const fd = new FormData();
    fd.append("period", period); fd.append("country", country); fd.append("file", file, file.name);
    return form<PayReview>("/hr-legal/payroll/reviews", fd);
  },
  resolveFinding: (review: string, idx: number, note: string) => call<PayReview>("POST", `/hr-legal/payroll/reviews/${review}/findings/${idx}/resolve`, { note }),
  cases: () => call<{ cases: CaseRow[]; can_open: boolean }>("GET", "/hr-legal/cases"),
  openCase: (type: string, title: string, reason: string, members: string[]) => call<CaseRow>("POST", "/hr-legal/cases", { type, title, reason, members }),
  envelopes: () => MOCK ? empty({ envelopes: [] as Envelope[] }) : call<{ envelopes: Envelope[] }>("GET", "/hr-legal/envelopes"),
  approveEnvelope: (id: string) => call<Envelope>("POST", `/hr-legal/envelopes/${id}/approve`),
  refreshEnvelope: (id: string) => call<Envelope>("POST", `/hr-legal/envelopes/${id}/refresh`),
  channel: (country: string) => call<{ configured: boolean; channel: { name: string; url: string; contact: string } }>("GET", `/hr-legal/report-channel?country=${encodeURIComponent(country)}`),
};
