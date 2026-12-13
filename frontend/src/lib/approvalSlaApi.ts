import { MOCK } from "./config";
import { call } from "./api";
import type { SlaConfig, SlaView } from "./approvalSlaLogic";

/** «Plazos de aprobación». Contract: backend/internal/api/approval_sla.go. The organization is dept_id "" (the path says "org"). */
export const approvalSlaApi = {
  list: async (): Promise<SlaView> => (MOCK ? { plazos: [], can_edit: true } : call<SlaView>("GET", "/approvals/sla")),
  set: (c: SlaConfig): Promise<SlaConfig> => call("PUT", "/approvals/sla", c),
  clear: (dept: string) => call("DELETE", `/approvals/sla/${dept === "" ? "org" : encodeURIComponent(dept)}`),
};
