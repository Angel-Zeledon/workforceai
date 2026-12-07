import { call } from "./api";
import { MOCK } from "./config";
import { readImpact, type AgentImpact, type Rules } from "./overridesLogic";

/** Contract: backend/internal/api/dept_defaults.go (GET/PUT /offices/{id}/defaults). The rules of a department that its
 *  positions and agents inherit. Only the direction and the leader of the department see them; a leader only tightens. */

export interface DeptRulesView {
  office_id: string;
  office_name: string;
  defaults: Rules & { office_id: string };
  viewer_level: "direction" | "leader";
  lower_only: boolean;
  /** The company's own default level in plain words ("" = none): the bound of a leader when the department has none. */
  company_level: string;
  agents: number;
}

const enc = encodeURIComponent;
const path = (office: string) => `/offices/${enc(office)}/defaults`;

const mockView = (office: string): DeptRulesView => ({
  office_id: office, office_name: "Legal", viewer_level: "direction", lower_only: false, company_level: "", agents: 3,
  defaults: { office_id: office, default_level: "approve_each", spend_cap_usd: 0, nothing_leaves: true },
});

export const deptDefaultsApi = {
  get: (office: string): Promise<DeptRulesView> => (MOCK ? Promise.resolve(mockView(office)) : call("GET", path(office))),
  /** `dryRun: true` saves nothing: it only says who follows and who keeps an own value. */
  put: async (office: string, r: Rules, dryRun = false): Promise<{ defaults: Rules; impact: AgentImpact; dry_run: boolean }> => {
    if (MOCK) return { defaults: r, impact: readImpact({ agents_changing: dryRun ? 2 : 0, agents_kept: dryRun ? 1 : 0 }), dry_run: dryRun };
    const res = await call<{ defaults: Rules; impact: unknown; dry_run: boolean }>("PUT", path(office), {
      default_level: r.default_level, spend_cap_usd: r.spend_cap_usd, nothing_leaves: r.nothing_leaves, dry_run: dryRun,
    });
    return { defaults: res.defaults, impact: readImpact(res.impact), dry_run: res.dry_run };
  },
};
