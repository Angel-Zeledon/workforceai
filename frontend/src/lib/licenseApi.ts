import { call, ApiError } from "./api";
import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";

/** Contract: backend/internal/api/license.go (docs/onprem/licencia.md). */
export type LicenseState = "valid" | "expiring" | "grace" | "expired" | "invalid" | "missing";

export interface LicenseBrief { mode: "hosted" | "onprem"; state: LicenseState; read_only: boolean; days_left: number; warn: boolean }

export interface LicenseStatus {
  state: LicenseState; read_only: boolean; customer?: string; edition?: string; license_id?: string;
  seats: number; departments: number; modules: string[]; perpetual: boolean;
  valid_until?: string; grace_until?: string; maintenance_until?: string; maintenance_expired: boolean;
  days_left: number; clock_rollback: boolean; reason?: string;
}
export interface LicenseView {
  mode: "hosted" | "onprem"; status: LicenseStatus; usage: { seats: number; departments: number };
  modules: { id: string; covered: boolean }[];
}
export interface OfflineEndpoint { component: string; setting: string; host: string; external: boolean; note?: string }
export interface OfflineReport { offline_mode: boolean; endpoints: OfflineEndpoint[]; external: OfflineEndpoint[]; clean: boolean }

export const licenseApi = {
  brief: () => (MOCK ? Promise.resolve<LicenseBrief>({ mode: "hosted", state: "valid", read_only: false, days_left: 0, warn: false }) : call<LicenseBrief>("GET", "/license/status")),
  view: () => call<LicenseView>("GET", "/license"),
  offline: () => call<OfflineReport>("GET", "/system/offline"),
  /** The file is sent as it is (the server verifies the signature); a refusal carries a stable `code`. */
  async upload(file: File): Promise<LicenseView> {
    const res = await authFetch(`${API_URL}/license`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: await file.arrayBuffer(), cache: "no-store" });
    const text = await res.text();
    if (!res.ok) {
      let code: string | undefined;
      try { const j = JSON.parse(text) as { code?: unknown }; if (typeof j?.code === "string") code = j.code; } catch { /* no JSON */ }
      throw new ApiError(`POST /license -> ${res.status}`, res.status, code);
    }
    return call<LicenseView>("GET", "/license");
  },
};
