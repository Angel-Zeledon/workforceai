import { MOCK } from "./config";
import { call } from "./api";
import { toBody, type RulesDraft, type RulesView } from "./policyRulesLogic";

/** GET/PUT /policy/rules (the owner edits, everyone who sees approvals reads). In mock mode the rules live in memory. */
let mockView: RulesView = {
  approval_amount_usd: 500, always_approve: [], enforced: true,
  baseline: [],
  governance: { amount_tiers: [{ amount_above: 5000, role: "admin" }], new_recipient_requires_approval: true },
};

export const policyRules = {
  get: async (): Promise<RulesView> => {
    if (MOCK) return structuredClone(mockView);
    const v = await call<Partial<RulesView>>("GET", "/policy/rules");
    return { approval_amount_usd: 0, always_approve: [], governance: {}, enforced: false, baseline: [], ...v };
  },
  save: async (d: RulesDraft, base: RulesView): Promise<RulesView> => {
    const body = toBody(d, base);
    if (MOCK) {
      mockView = { ...mockView, ...body, enforced: true };
      return structuredClone(mockView);
    }
    const v = await call<Partial<RulesView>>("PUT", "/policy/rules", body);
    return { approval_amount_usd: 0, always_approve: [], governance: {}, enforced: false, baseline: [], ...v };
  },
};
