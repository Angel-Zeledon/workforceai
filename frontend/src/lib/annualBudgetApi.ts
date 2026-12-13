import { MOCK } from "./config";
import { call } from "./api";
import type { AbLine, AbPlan, AbView, Invoice } from "./annualBudgetLogic";

/** «Presupuesto anual» y facturas. Contract: backend/internal/api/procurement.go. The invoices are issued by the operator: read only here. */
export const annualBudgetApi = {
  get: async (year: number): Promise<AbView> => (MOCK ? { plan: null, can_edit: true } : call<AbView>("GET", `/budget/annual?year=${year}`)),
  save: (year: number, b: { start_month: number; total_cents: number; lines: AbLine[] }): Promise<AbPlan> => call("PUT", `/budget/annual/${year}`, b),
  approve: (year: number): Promise<AbPlan> => call("POST", `/budget/annual/${year}/approve`),
  reopen: (year: number, reason: string): Promise<AbPlan> => call("POST", `/budget/annual/${year}/reopen`, { reason }),
  invoices: async (): Promise<Invoice[]> => (MOCK ? [] : (await call<{ invoices: Invoice[] | null }>("GET", "/invoices")).invoices ?? []),
};
