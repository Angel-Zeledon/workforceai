import { MOCK } from "./config";
import { call } from "./api";
import { DEFAULT_CAPS, type BudgetPeriod, type CapMode, type CapScope, type CapsInfo } from "./budgetCapsLogic";

/** Mode and period of the spending caps. Contract: backend/internal/api/budget_caps.go. */

let mock: CapsInfo = { ...DEFAULT_CAPS, can_edit_period: true, can_edit_all: true };

export const budgetCapsApi = {
  get: async (): Promise<CapsInfo> => (MOCK ? { ...mock } : call<CapsInfo>("GET", "/budget/caps")),
  /** Direction only. */
  setPeriod: async (kind: BudgetPeriod["kind"], startMonth: number): Promise<void> => {
    if (MOCK) { mock = { ...mock, period: { kind, start_month: startMonth } }; return; }
    await call("PUT", "/budget/caps/period", { kind, start_month: startMonth });
  },
  setMode: async (scope: CapScope, id: string, mode: CapMode): Promise<void> => {
    if (MOCK) { mock = { ...mock, modes: { ...mock.modes, [`${scope}/${id}`]: mode } }; return; }
    await call("PUT", "/budget/caps/mode", { scope, id, mode });
  },
  /** The alert thresholds of a cap, e.g. [50, 80, 100]; an empty list goes back to the default notice. */
  setAlerts: async (scope: CapScope, id: string, pcts: number[]): Promise<void> => {
    if (MOCK) { mock = { ...mock, alerts: { ...(mock.alerts ?? {}), [`${scope}/${id}`]: pcts } }; return; }
    await call("PUT", "/budget/caps/alerts", { scope, id, pcts });
  },
  /** The leader (or the direction) approves an extra amount for the period the request was made in. */
  approve: async (id: string, extraUsd: number): Promise<void> => { if (!MOCK) await call("POST", `/budget/overages/${encodeURIComponent(id)}/approve`, { extra_usd: extraUsd }); },
  deny: async (id: string): Promise<void> => { if (!MOCK) await call("POST", `/budget/overages/${encodeURIComponent(id)}/deny`); },
};
