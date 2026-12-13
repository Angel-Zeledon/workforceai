import { MOCK } from "./config";
import { call } from "./api";
import { toBody, type RulesDraft, type RulesView } from "./policyRulesLogic";
import { officesApi } from "./officesApi";
import { positionsApi } from "./positions";

/** GET/PUT /policy/rules (the owner edits, everyone who sees approvals reads). In mock mode the rules live in memory. */
let mockView: RulesView = {
  approval_amount_usd: 500, always_approve: [], enforced: true,
  baseline: [],
  governance: { amount_tiers: [{ amount_above: 5000, role: "admin", approver: { kind: "direction" } }], new_recipient_requires_approval: true },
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

/** POST /policy/explain: why a call would be allowed, sent to approval or denied (Cumplimiento and the business direction). */
export interface ExplainResult {
  verdict: { Effect?: string; effect?: string; Reason?: string; reason?: string; RuleID?: string; rule_id?: string; Trace?: string[]; trace?: string[] };
  access: { effect: string; rule_id?: string; reason?: string; matched?: string[]; evals?: { id: string; description?: string; effect: string; matched: boolean; why?: string[] }[] };
  requester?: { ID?: string; Kind?: string; Roles?: string[]; Functions?: string[]; DeptPath?: string[] };
  class?: string;
}
export const policyExplain = {
  run: async (b: { user_id: string; agent_id: string; tool: string; action: string; read: boolean; args?: Record<string, unknown> }): Promise<ExplainResult> => {
    if (MOCK) return { verdict: { effect: "allow" }, access: { effect: "allow", evals: [] }, class: b.read ? "READ" : "WRITE" };
    return call<ExplainResult>("POST", "/policy/explain", b);
  },
};

/** One department with who answers for its budget (GET /policy/budget-owners). `owner_id` "" = nobody was named: its leader. */
export interface BudgetOwnerRow {
  department_id: string; department_name: string; parent_id?: string;
  owner_id: string; owner_name?: string; effective_id?: string; effective_name?: string;
}
let mockOwners: Record<string, string> = {};
const MOCK_DEPTS = [{ id: "d-fin", name: "Finanzas" }, { id: "d-ap", name: "Cuentas por pagar", parent: "d-fin" }, { id: "d-prov", name: "Proveedores nacionales", parent: "d-ap" }];
const MOCK_PEOPLE = [{ user_id: "u_marta", name: "Marta Soto" }, { user_id: "u_legal", name: "Rodrigo Pineda" }];

export const budgetOwnersApi = {
  list: async (): Promise<BudgetOwnerRow[]> => {
    if (MOCK) {
      return MOCK_DEPTS.map((d) => ({ department_id: d.id, department_name: d.name, parent_id: d.parent, owner_id: mockOwners[d.id] ?? "",
        owner_name: MOCK_PEOPLE.find((p) => p.user_id === mockOwners[d.id])?.name, effective_id: mockOwners[d.id] ?? "u_marta",
        effective_name: MOCK_PEOPLE.find((p) => p.user_id === (mockOwners[d.id] ?? "u_marta"))?.name }));
    }
    const r = await call<{ departments?: BudgetOwnerRow[] }>("GET", "/policy/budget-owners");
    return Array.isArray(r?.departments) ? r.departments : [];
  },
  set: async (department: string, user: string): Promise<BudgetOwnerRow[]> => {
    if (MOCK) { mockOwners = { ...mockOwners, [department]: user }; return budgetOwnersApi.list(); }
    const r = await call<{ departments?: BudgetOwnerRow[] }>("PUT", `/policy/budget-owners/${encodeURIComponent(department)}`, { user_id: user });
    return Array.isArray(r?.departments) ? r.departments : [];
  },
};

/** The people and positions a rule can name as approver. */
export interface ApproverChoices { people: { id: string; name: string }[]; positions: { id: string; name: string; office: string }[] }

export async function loadApproverChoices(): Promise<ApproverChoices> {
  if (MOCK) return { people: MOCK_PEOPLE.map((p) => ({ id: p.user_id, name: p.name })), positions: [] };
  const r = await officesApi.list();
  const general = r.offices.find((o) => o.general) ?? r.offices[0];
  const people = (general?.members ?? []).map((m) => ({ id: m.user_id, name: m.name })).sort((a, b) => a.name.localeCompare(b.name));
  const positions: ApproverChoices["positions"] = [];
  await Promise.all(r.offices.filter((o) => !o.general).map(async (o) => {
    try {
      const v = await positionsApi.list(o.id);
      for (const p of v.positions) positions.push({ id: p.id, name: p.name, office: o.name });
    } catch { /* a department the person cannot enter has no positions to name */ }
  }));
  positions.sort((a, b) => (a.office + a.name).localeCompare(b.office + b.name));
  return { people, positions };
}
