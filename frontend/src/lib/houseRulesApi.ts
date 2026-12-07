import { call } from "./api";
import { MOCK } from "./config";
import type { RulesScope, RulesVersion, RulesView } from "./houseRulesLogic";

/** "Cómo trabajamos". Contract: backend/internal/api/house_rules.go (GET/PUT /rules, GET /rules/history, POST /rules/restore). */
const q = (scope: RulesScope, ref: string) => `scope=${scope}&ref=${encodeURIComponent(scope === "company" ? "" : ref)}`;
const mock = () => import("./mock/house-rules-mock").then((m) => m.mockRules);

export const houseRulesApi = {
  get: async (scope: RulesScope, ref = ""): Promise<RulesView> => (MOCK ? (await mock()).get(scope, ref) : call<RulesView>("GET", `/rules?${q(scope, ref)}`)),
  save: async (scope: RulesScope, ref: string, body: string): Promise<RulesVersion> =>
    (MOCK ? (await mock()).set(scope, ref, body) : call<RulesVersion>("PUT", "/rules", { scope, ref: scope === "company" ? "" : ref, body })),
  history: async (scope: RulesScope, ref = ""): Promise<RulesVersion[]> => {
    if (MOCK) return (await mock()).history(scope, ref);
    const rows = await call<RulesVersion[]>("GET", `/rules/history?${q(scope, ref)}`);
    return Array.isArray(rows) ? rows : [];
  },
  restore: async (scope: RulesScope, ref: string, version: number): Promise<RulesVersion> =>
    (MOCK ? (await mock()).restore(scope, ref, version) : call<RulesVersion>("POST", "/rules/restore", { scope, ref: scope === "company" ? "" : ref, version })),
};
