import { call } from "./api";
import { MOCK } from "./config";
import type { Connection } from "./connections/types";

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

export interface ErpProfileChangeResult { connection: Connection; demoted: string[] }

export const erpProfilesApi = {
  /** Changes the profile of a saved connection ("" removes it). Read-only tools the new profile says write become actions. */
  setProfile: async (connectionId: string, profile: string): Promise<ErpProfileChangeResult> => {
    const r = await call<Partial<ErpProfileChangeResult>>("PUT", `/connections/${encodeURIComponent(connectionId)}/erp-profile`, { profile });
    return { connection: r.connection as Connection, demoted: r.demoted ?? [] };
  },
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
