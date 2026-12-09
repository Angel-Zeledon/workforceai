import { call } from "./api";
import { MOCK } from "./config";
import type { DirectionRow } from "./directionLogic";
import type { AdoptionDept, AdoptionReport, AdoptionWeek } from "./adoptionLogic";

/** Contract: backend/internal/api/direction.go (GET /direction/departments, owner and admins only). */
export const directionApi = {
  /** Contract: backend/internal/api/direction_adoption.go (GET /direction/adoption; owner, admins and the leads of the departments they lead). */
  adoption: (weeks: number, office: string): Promise<AdoptionReport> => {
    if (MOCK) return Promise.resolve(mockAdoption(weeks, office));
    const q = new URLSearchParams({ weeks: String(weeks) });
    if (office) q.set("office", office);
    return call<AdoptionReport>("GET", `/direction/adoption?${q}`);
  },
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
        oldest_pending_at: ago(52), needs_attention: true, spent_month_usd: 41.2, certified: 1, trained: 5, folder_path: "/Offices/Ventas" },
      { ...base, id: "legal", name: "Legal", leads: [lead("u_legal", "Rodrigo Pineda")], people: 4, agents: 2, work_in_progress: 1, pending_approvals: 1,
        oldest_pending_at: ago(5), needs_attention: true, spent_month_usd: 12.75, certified: 1, trained: 2, folder_path: "/Offices/Legal" },
      { ...base, id: "general", name: "General", general: true, leads: [lead("demo", "Demo")], people: 21, agents: 4, work_in_progress: 2, pending_approvals: 0,
        spent_month_usd: 18.4, certified: 2, trained: 9, folder_path: "" },
      { ...base, id: "contabilidad", name: "Contabilidad", visibility: "private", leads: [lead("demo", "Demo"), lead("u_laura", "Laura Méndez")], people: 3, agents: 2,
        work_in_progress: 0, pending_approvals: 0, spent_month_usd: 6.1, certified: 1, trained: 3, folder_path: "/Offices/Contabilidad" },
      { ...base, id: "direccion", name: "Dirección", visibility: "private", leads: [lead("u_dir", "Carmen Ibarra")], people: 3, agents: 0,
        work_in_progress: 0, pending_approvals: 0, spent_month_usd: 0, certified: 1, trained: 1, folder_path: "/Offices/Dirección" },
    ],
  };
}

/** Demo adoption: a calm rise in use over twelve weeks; Contabilidad is private (numbers only). */
function mockAdoption(weeks: number, office: string): AdoptionReport {
  const monday = new Date();
  monday.setUTCHours(0, 0, 0, 0);
  monday.setUTCDate(monday.getUTCDate() - ((monday.getUTCDay() + 6) % 7));
  const starts = Array.from({ length: weeks }, (_, i) => new Date(monday.getTime() - (weeks - 1 - i) * 7 * 86400_000).toISOString().slice(0, 10));
  const mk = (id: string, name: string, people: number, base: number, o: Partial<AdoptionDept> = {}): AdoptionDept => {
    const ws: AdoptionWeek[] = starts.map((start, i) => {
      const k = i + 12 - weeks; // position in the twelve weeks, so the shape does not change with the range
      const active = Math.min(people, Math.round(base * (0.4 + k * 0.07)) + (k % 3 === 2 ? 1 : 0));
      return { start, active_people: active, conversations: active * 4 + k, requests_done: Math.round(active * 0.8), approvals_decided: Math.round(active * 0.5),
        avg_decision_hours: active ? Math.round((6 - k * 0.3 + (k % 2)) * 10) / 10 : null };
    });
    const sum = (f: (w: AdoptionWeek) => number) => ws.reduce((a, w) => a + f(w), 0);
    const decided = sum((w) => w.approvals_decided);
    return { id, name, general: id === "general", visibility: "open", counts_only: false, people,
      active_people_range: Math.min(people, Math.max(...ws.map((w) => w.active_people)) + 1), not_started_count: 0, not_started: [], certified: Math.round(people / 6), trained: Math.round(people / 3),
      weeks: ws, totals: { conversations: sum((w) => w.conversations), requests_done: sum((w) => w.requests_done), approvals_decided: decided,
        avg_decision_hours: decided ? Math.round((ws.reduce((a, w) => a + (w.avg_decision_hours ?? 0) * w.approvals_decided, 0) / decided) * 10) / 10 : null },
      top_agents: [{ agent_id: `${id}-1`, name: "Asistente", uses: 40 + base }, { agent_id: `${id}-2`, name: "Redactor", uses: 22 + base }, { agent_id: `${id}-3`, name: "Analista", uses: 9 }],
      agents_used: 3, ...o };
  };
  const all = [
    mk("general", "General", 21, 12, { not_started_count: 3, not_started: [{ user_id: "u1", name: "Luis Prado" }, { user_id: "u2", name: "Sofía Vera" }, { user_id: "u3", name: "Iván Cruz" }] }),
    mk("ventas", "Ventas", 8, 6, { not_started_count: 1, not_started: [{ user_id: "u4", name: "Paula Rey" }] }),
    mk("legal", "Legal", 4, 2),
    mk("contabilidad", "Contabilidad", 3, 2, { visibility: "private", counts_only: true, top_agents: [], not_started_count: 1 }),
  ];
  return { weeks: starts, departments: office ? all.filter((d) => d.id === office) : all };
}
