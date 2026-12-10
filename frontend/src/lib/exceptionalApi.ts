import { MOCK } from "./config";
import { call } from "./api";
import { readFunctions } from "./functionsLogic";
import type { ExceptionalCase } from "./exceptionalLogic";

/** Exceptional access to a private department. Contract: backend/internal/api/functions.go. */
export const exceptionalApi = {
  /** What the person holds of the functions of direction. */
  functions: async (): Promise<string[]> => (MOCK ? ["business", "platform", "compliance", "finance"] : readFunctions((await call<{ functions: string[] }>("GET", "/me/functions")).functions)),
  list: async (): Promise<ExceptionalCase[]> => (MOCK ? [] : (await call<{ cases: ExceptionalCase[] }>("GET", "/compliance/exceptional-access")).cases ?? []),
  offices: async (): Promise<{ id: string; name: string }[]> => (MOCK ? [] : (await call<{ offices: { id: string; name: string }[] }>("GET", "/compliance/exceptional-access/offices")).offices ?? []),
  request: async (office_id: string, reason: string, hours: number, extra: { kind?: string; confidential?: boolean; legal_basis?: string } = {}): Promise<void> => { if (!MOCK) await call("POST", "/compliance/exceptional-access", { office_id, reason, hours, ...extra }); },
  decide: async (id: string, approve: boolean, note = ""): Promise<void> => { if (!MOCK) await call("POST", `/compliance/exceptional-access/${encodeURIComponent(id)}/decision`, { approve, note }); },
  revoke: async (id: string): Promise<void> => { if (!MOCK) await call("POST", `/compliance/exceptional-access/${encodeURIComponent(id)}/revoke`, {}); },
  /** The leader of a department (or the direction of the business): what was asked and decided about their department. */
  history: async (office: string): Promise<ExceptionalCase[]> => (MOCK ? [] : (await call<{ cases: ExceptionalCase[] }>("GET", `/offices/${encodeURIComponent(office)}/exceptional-access`)).cases ?? []),
};
