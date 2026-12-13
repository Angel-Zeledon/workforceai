import { call } from "./api";
import { MOCK } from "./config";
import { readStops, type OfficeStopList } from "./officeStopLogic";
import type { Allowance, CapabilityClass } from "./riskLogic";

/** Contract: backend/internal/api/office_stop.go and write_allowances.go. */

// Demo (no server): the stops live in memory for the session.
let mockStops: OfficeStopList = { stops: [], all: true, manageable: [] };

export const officeStopApi = {
  list: async (): Promise<OfficeStopList> => (MOCK ? mockStops : readStops(await call("GET", "/org/office-stops"))),
  stop: async (officeId: string, reason: string, name: string): Promise<OfficeStopList> => {
    if (MOCK) {
      mockStops = { ...mockStops, stops: [...mockStops.stops.filter((s) => s.office_id !== officeId),
        { office_id: officeId, name, reason, stopped_by: "demo", stopped_by_name: "Demo", stopped_at: new Date().toISOString(), can_resume: true }] };
      return mockStops;
    }
    return readStops(await call("POST", `/offices/${encodeURIComponent(officeId)}/stop`, { reason }));
  },
  resume: async (officeId: string, reason: string): Promise<OfficeStopList> => {
    if (MOCK) { mockStops = { ...mockStops, stops: mockStops.stops.filter((s) => s.office_id !== officeId) }; return mockStops; }
    return readStops(await call("POST", `/offices/${encodeURIComponent(officeId)}/resume`, { reason }));
  },
};

export interface AllowanceList { allowances: Allowance[]; can_edit: boolean }

export const riskApi = {
  classes: async (): Promise<CapabilityClass[]> => {
    if (MOCK) return [];
    const r = await call<{ capabilities?: CapabilityClass[] }>("GET", "/connections/risk-classes");
    return Array.isArray(r.capabilities) ? r.capabilities : [];
  },
  allowances: async (): Promise<AllowanceList> => {
    if (MOCK) return { allowances: [], can_edit: true };
    const r = await call<Partial<AllowanceList>>("GET", "/compliance/write-allowances");
    return { allowances: Array.isArray(r.allowances) ? r.allowances : [], can_edit: r.can_edit === true };
  },
  setAllowance: async (a: { dept_id: string; capability: string; allow: boolean; reason: string }): Promise<AllowanceList> => {
    const r = await call<Partial<AllowanceList>>("PUT", "/compliance/write-allowances", a);
    return { allowances: Array.isArray(r.allowances) ? r.allowances : [], can_edit: r.can_edit === true };
  },
  clearAllowance: async (dept_id: string, capability: string): Promise<AllowanceList> => {
    const r = await call<Partial<AllowanceList>>("DELETE", "/compliance/write-allowances", { dept_id, capability });
    return { allowances: Array.isArray(r.allowances) ? r.allowances : [], can_edit: r.can_edit === true };
  },
};
