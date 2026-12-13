import { MOCK } from "./config";
import { call } from "./api";
import type { FinConfig, FinCustomer, FinInvoice } from "./finControlsLogic";

/** Financial controls. Contract: backend/internal/api/fincontrols.go. */
const enc = encodeURIComponent;

export interface FiscalAnswer { valid: boolean; level: string; problem_codes?: string[]; warning_codes?: string[]; disclaimer_code?: string }
export interface ListInfo { name: string; kind: string; version: string; test?: boolean; entries?: unknown[] }

export const finControlsApi = {
  receivables: async (): Promise<{ invoices: FinInvoice[] }> => (MOCK ? { invoices: [] } : call("GET", "/receivables")),
  openDispute: (b: { invoice: string; customer: string; reason: string }): Promise<FinInvoice> => call("POST", "/receivables/disputes", b),
  resolveDispute: (invoice: string, note: string): Promise<FinInvoice> => call("POST", `/receivables/disputes/${enc(invoice)}/resolve`, { note }),
  promise: (b: { invoice: string; customer: string; date: string; amount: number }): Promise<FinInvoice> => call("POST", "/receivables/promises", b),
  keepPromise: (invoice: string): Promise<FinInvoice> => call("POST", `/receivables/promises/${enc(invoice)}/kept`, {}),

  customers: async (): Promise<{ customers: FinCustomer[] }> => (MOCK ? { customers: [] } : call("GET", "/customers")),
  register: (b: { name: string; country: string; tax_id: string }): Promise<FinCustomer> => call("POST", "/customers", b),
  fiscal: (b: { name: string; country: string; rfc: string; regime: string; postal_code: string; cfdi_use: string }): Promise<FiscalAnswer> => call("POST", "/customers/fiscal", b),
  screen: (name: string): Promise<unknown> => call("POST", "/customers/screen", { name }),
  resolveScreening: (name: string, decision: string, note: string): Promise<unknown> => call("POST", "/customers/screening/resolve", { name, decision, note }),
  credit: (name: string, amount: number, currency: string): Promise<unknown> => call("POST", "/customers/credit", { name, amount, currency }),
  rescreen: (): Promise<{ screened: number }> => call("POST", "/customers/rescreen", {}),
  lists: async (): Promise<{ lists: ListInfo[] }> => (MOCK ? { lists: [] } : call("GET", "/screening/lists")),

  config: async (): Promise<FinConfig> => (MOCK ? { hiring: {} } : call("GET", "/fin/config")),
  saveConfig: (c: FinConfig): Promise<FinConfig> => call("PUT", "/fin/config", c),
};
