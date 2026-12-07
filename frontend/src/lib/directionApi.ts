import { call } from "./api";
import { MOCK } from "./config";
import type { DirectionRow } from "./directionLogic";

/** Contract: backend/internal/api/direction.go (GET /direction/departments, owner and admins only). */
export const directionApi = {
  list: (): Promise<{ departments: DirectionRow[] }> => (MOCK ? Promise.resolve(mockPanel()) : call<{ departments: DirectionRow[] }>("GET", "/direction/departments")),
};

const ago = (h: number) => new Date(Date.now() - h * 3600_000).toISOString();
const lead = (user_id: string, name: string) => ({ user_id, name });

/** Demo: the same offices as lib/mock/agent-offices-mock.ts, with something waiting in two of them. */
function mockPanel(): { departments: DirectionRow[] } {
  const base = { visibility: "open" as const, general: false, oldest_pending_at: null, needs_attention: false };
  return {
    departments: [
      { ...base, id: "ventas", name: "Ventas", leads: [lead("u_marta", "Marta Soto")], people: 8, agents: 3, work_in_progress: 4, pending_approvals: 3,
        oldest_pending_at: ago(52), needs_attention: true, spent_month_usd: 41.2, certified: 5, folder_path: "/Offices/Ventas" },
      { ...base, id: "legal", name: "Legal", leads: [lead("u_legal", "Rodrigo Pineda")], people: 4, agents: 2, work_in_progress: 1, pending_approvals: 1,
        oldest_pending_at: ago(5), needs_attention: true, spent_month_usd: 12.75, certified: 2, folder_path: "/Offices/Legal" },
      { ...base, id: "general", name: "General", general: true, leads: [lead("demo", "Demo")], people: 21, agents: 4, work_in_progress: 2, pending_approvals: 0,
        spent_month_usd: 18.4, certified: 9, folder_path: "" },
      { ...base, id: "contabilidad", name: "Contabilidad", visibility: "private", leads: [lead("demo", "Demo"), lead("u_laura", "Laura Méndez")], people: 3, agents: 2,
        work_in_progress: 0, pending_approvals: 0, spent_month_usd: 6.1, certified: 3, folder_path: "/Offices/Contabilidad" },
      { ...base, id: "direccion", name: "Dirección", visibility: "private", leads: [lead("u_dir", "Carmen Ibarra")], people: 3, agents: 0,
        work_in_progress: 0, pending_approvals: 0, spent_month_usd: 0, certified: 1, folder_path: "/Offices/Dirección" },
    ],
  };
}
