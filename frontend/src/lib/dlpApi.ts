import { call } from "./api";
import { MOCK } from "./config";

/** Data protection rules (DLP): what may not leave toward a connector, or come back from it. Contract:
 *  backend/internal/api/dlp.go. The server says who can change (`can_change`); the screen only shows. */
export type DlpScope = "office" | "connection" | "agent";
export type DlpDirection = "out" | "in" | "both";
export type DlpAction = "mask" | "block";
export const DLP_DIRECTIONS: DlpDirection[] = ["out", "in", "both"];
export const DLP_ACTIONS: DlpAction[] = ["mask", "block"];

export interface DlpDetector { id: string; label: string }
export interface DlpRule {
  id: string; scope: DlpScope; target_id: string; direction: DlpDirection; detectors: string[]; keywords?: string[];
  action: DlpAction; note?: string; created_at?: string;
  /** Inherited rules: where they come from, in words. */
  origin?: string;
}
export interface DlpRuleBody { scope: DlpScope; target_id: string; direction: DlpDirection; detectors: string[]; keywords?: string[]; action: DlpAction; note?: string }
export interface DlpOfficeView { office_id: string; office_name: string; own: DlpRule[]; inherited: DlpRule[]; can_change: boolean }
export interface DlpDetectors { detectors: DlpDetector[]; can_change: boolean }

export const dlpApi = {
  detectors: async (): Promise<DlpDetectors> => {
    if (MOCK) return { detectors: [], can_change: false };
    const r = await call<Partial<DlpDetectors>>("GET", "/dlp/detectors");
    return { detectors: r.detectors ?? [], can_change: !!r.can_change };
  },
  office: async (officeId: string): Promise<DlpOfficeView> => {
    if (MOCK) return { office_id: officeId, office_name: "", own: [], inherited: [], can_change: false };
    const r = await call<Partial<DlpOfficeView>>("GET", `/offices/${encodeURIComponent(officeId)}/dlp`);
    return { office_id: r.office_id ?? officeId, office_name: r.office_name ?? "", own: r.own ?? [], inherited: r.inherited ?? [], can_change: !!r.can_change };
  },
  /** Every rule of the company: only platform administration and compliance may ask (the others get "not found"). */
  rules: async (): Promise<DlpRule[]> => {
    if (MOCK) return [];
    const r = await call<{ rules?: DlpRule[] }>("GET", "/dlp/rules");
    return r.rules ?? [];
  },
  create: (b: DlpRuleBody) => call<DlpRule>("POST", "/dlp/rules", b),
  update: (id: string, b: DlpRuleBody) => call<DlpRule>("PATCH", `/dlp/rules/${encodeURIComponent(id)}`, b),
  remove: async (id: string): Promise<void> => { await call("DELETE", `/dlp/rules/${encodeURIComponent(id)}`); },
};
