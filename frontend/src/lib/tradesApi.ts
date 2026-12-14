import { call } from "./api";
import { MOCK } from "./config";
import { authFetch } from "./session";
import { API_URL } from "./config";

/** Treasury, compliance and quality records. Contract: backend/internal/api/trades.go. In mock mode nothing is invented. */
export const tradesApi = {
  list: async (path: string, office: string, key: string): Promise<Record<string, unknown>[]> => {
    if (MOCK) return [];
    const r = await call<Record<string, unknown> | Record<string, unknown>[] | null>("GET", `${path}${path.includes("?") ? "&" : "?"}office=${encodeURIComponent(office)}`);
    const rows = Array.isArray(r) ? r : (r as Record<string, unknown> | null)?.[key];
    return Array.isArray(rows) ? (rows as Record<string, unknown>[]) : [];
  },
  summary: async (path: string, office: string): Promise<Record<string, unknown>> => (MOCK ? {} : (await call<Record<string, unknown>>("GET", `${path}?office=${encodeURIComponent(office)}`)) ?? {}),
  post: (path: string, body: unknown) => call<unknown>("POST", path, body),
  download: async (path: string, name: string) => {
    const r = await authFetch(`${API_URL}${path}`);
    if (!r.ok) { await call("GET", path); throw new Error("download"); } // the same call again, to raise the usual coded error
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = url; a.download = name; a.click();
    URL.revokeObjectURL(url);
  },
};

export const SUMMARY_PATH = { treasury: "/treasury/summary", compliance: "/compliance/summary", quality: "/quality/indicators" } as const;
