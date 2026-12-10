import { call } from "./api";
import { MOCK } from "./config";

/** The ready-made ERP profiles (SAP, NetSuite, Dynamics, Odoo) and the report of one connection against its profile.
 *  Contract: backend/internal/erpprofiles (GET /erp-profiles, GET /connections/{id}/erp-report). */
export interface ErpTool { id: string; kind: "read" | "write"; category: string; critical: boolean }
export interface ErpEvent { id: string; category: string }
export interface ErpProfile { id: string; name: string; vendor?: string; tools: ErpTool[]; events: ErpEvent[] }

export interface ErpReportLine {
  name: string;
  kind: "read" | "write" | "unknown";
  known: boolean;
  category: string;
  critical: boolean;
  marked: "read" | "write";
  conflict: boolean;
  suggest_read_only: boolean;
}
export interface ErpReport { profile: string; lines: ErpReportLine[]; missing: string[] }

export const erpProfilesApi = {
  list: async (): Promise<ErpProfile[]> => {
    if (MOCK) return [];
    const r = await call<{ profiles?: ErpProfile[] }>("GET", "/erp-profiles");
    return Array.isArray(r?.profiles) ? r.profiles : [];
  },
  report: async (connectionId: string): Promise<ErpReport> => {
    if (MOCK) return { profile: "", lines: [], missing: [] };
    const r = await call<Partial<ErpReport>>("GET", `/connections/${encodeURIComponent(connectionId)}/erp-report`);
    return { profile: r.profile ?? "", lines: r.lines ?? [], missing: r.missing ?? [] };
  },
};
