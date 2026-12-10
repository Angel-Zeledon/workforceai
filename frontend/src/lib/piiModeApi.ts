import { call } from "./api";
import { MOCK } from "./config";

/** What a department's agents do with personal identifiers (tax IDs, national IDs, bank accounts).
 *  Contract: backend/internal/api/pii_mode.go (GET/PUT /offices/{id}/pii-mode, POST .../request). The server decides who
 *  can change it (`can_change`) or ask for a change (`can_request`); the screen only shows. */
export type PiiMode = "mask" | "strict" | "allow";
export const PII_MODES: PiiMode[] = ["mask", "strict", "allow"];

export interface PiiModeView {
  office_id: string;
  office_name: string;
  mode: PiiMode;
  updated_by?: string;
  updated_at?: string;
  can_request: boolean;
  can_change: boolean;
}

const path = (office: string) => `/offices/${encodeURIComponent(office)}/pii-mode`;
const demo = new Map<string, PiiMode>();
const demoView = (office: string): PiiModeView => ({ office_id: office, office_name: "", mode: demo.get(office) ?? "mask", can_request: true, can_change: true });

export const piiModeApi = {
  get: async (office: string): Promise<PiiModeView> => (MOCK ? demoView(office) : call<PiiModeView>("GET", path(office))),
  set: async (office: string, mode: PiiMode): Promise<PiiModeView> => {
    if (MOCK) { demo.set(office, mode); return demoView(office); }
    return call<PiiModeView>("PUT", path(office), { mode });
  },
  request: async (office: string, mode: PiiMode, note: string): Promise<void> => {
    if (MOCK) return;
    await call("POST", `${path(office)}/request`, { mode, note });
  },
};
