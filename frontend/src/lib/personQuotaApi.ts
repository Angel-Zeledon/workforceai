import { MOCK } from "./config";
import { call } from "./api";
import type { QuotaConfig, QuotaDept, QuotaMine, QuotaPeople, QuotaPerson, QuotaStatus } from "./personQuotaLogic";

/** Monthly quota per person. Contract: backend/internal/api/person_quota.go. */

const mockStatus = (spent: number, limit: number): QuotaStatus => ({
  limit_usd: limit, base_usd: limit, extra_usd: 0, spent_usd: spent, used_pct: Math.round((spent / limit) * 1000) / 10,
  state: spent >= limit ? "over" : spent >= limit * 0.8 ? "near" : "ok", custom: false,
});

const mockState = {
  mine: { ...mockStatus(8.4, 10), asked: false } as QuotaMine,
  config: { default_usd: 10 } as QuotaConfig,
  people: [
    { user_id: "u-ana", name: "Ana Torres", office_id: "ventas", office_name: "Ventas", editable: true, ...mockStatus(8.4, 10) },
    { user_id: "u-luis", name: "Luis Mora", office_id: "ventas", office_name: "Ventas", editable: true, ...mockStatus(3.1, 10) },
    { user_id: "u-eva", name: "Eva Ruiz", office_id: "legal", office_name: "Legal", editable: true, ...mockStatus(10, 10) },
  ] as QuotaPerson[],
  departments: [
    { office_id: "ventas", name: "Ventas", own_usd: null, effective_usd: 10, from: "company", asked: false },
    { office_id: "legal", name: "Legal", own_usd: 10, effective_usd: 10, from: "legal", asked: false },
  ] as QuotaDept[],
};

export const personQuotaApi = {
  /** My month: the line in the chat shows only when it is close or used up. */
  mine: async (): Promise<QuotaMine> => (MOCK ? { ...mockState.mine } : call<QuotaMine>("GET", "/quota/me")),
  /** "Pedir más": it reaches the administrators. */
  ask: async (): Promise<void> => {
    if (MOCK) { mockState.mine = { ...mockState.mine, asked: true }; return; }
    await call("POST", "/quota/me/requests");
  },
  /** Direction: everybody; a leader: the people of their departments. */
  people: async (): Promise<QuotaPeople> => (MOCK
    ? { month_start: "", config: mockState.config, can_edit_config: true, people: mockState.people, departments: mockState.departments }
    : call<QuotaPeople>("GET", "/quota/people")),
  setConfig: async (c: QuotaConfig): Promise<void> => {
    if (MOCK) { mockState.config = c; return; }
    await call("PUT", "/quota/config", c);
  },
  /** null = follow the default; 0 = no quota for that person. */
  setPerson: async (userId: string, usd: number | null): Promise<void> => {
    if (MOCK) {
      mockState.people = mockState.people.map((p) => (p.user_id === userId ? { ...p, ...mockStatus(p.spent_usd, usd ?? mockState.config.default_usd), custom: usd !== null } : p));
      return;
    }
    await call("PUT", `/quota/people/${encodeURIComponent(userId)}`, { monthly_usd: usd });
  },
  /** The monthly limit of each account of a department; null = follow the one above or the company. */
  setDepartment: async (officeId: string, usd: number | null): Promise<void> => {
    if (MOCK) {
      mockState.departments = mockState.departments.map((d) => (d.office_id === officeId
        ? { ...d, own_usd: usd, effective_usd: usd || mockState.config.default_usd, from: usd ? officeId : "company", asked: false } : d));
      return;
    }
    await call("PUT", `/quota/departments/${encodeURIComponent(officeId)}`, { monthly_usd: usd });
  },
  /** The leader asks the administrators for a higher limit for the whole department. */
  askDepartment: async (officeId: string, note: string): Promise<void> => {
    if (MOCK) { mockState.departments = mockState.departments.map((d) => (d.office_id === officeId ? { ...d, asked: true } : d)); return; }
    await call("POST", `/quota/departments/${encodeURIComponent(officeId)}/requests`, { note });
  },
  /** An administrator answers: `usd` is the extra of this month for an account, or the new monthly limit for a department. */
  approve: async (id: string, scope: "account" | "department", usd: number): Promise<void> => { if (!MOCK) await call("POST", `/quota/requests/${encodeURIComponent(id)}/approve`, scope === "department" ? { monthly_usd: usd } : { extra_usd: usd }); },
  deny: async (id: string): Promise<void> => { if (!MOCK) await call("POST", `/quota/requests/${encodeURIComponent(id)}/deny`); },
};
