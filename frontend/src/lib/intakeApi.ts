import { API_URL, MOCK } from "./config";
import { call } from "./api";
import { authFetch } from "./session";
import type { Intake, IntakeList } from "./intakeLogic";

/** La ficha del agente. Contrato: backend/internal/api/agent_intake.go. */

const demoFicha = (id: string): Intake => ({
  agent_id: id, agent_name: id, office_id: "general", office_name: "General", responsible: "", purpose: "", data: [], status: "pending", registered: false, legacy: true, exists: false,
  held: false, systems: [], actions: [], level: "low", reasons: ["low_only_public"], route: "leader", can_edit: true, can_decide: false, sole_approver: false, self_approved: false,
});
const demo: Record<string, Intake> = {};

/** Descarga el inventario de agentes (CSV) con una petición autenticada. Solo la dirección. */
export async function downloadInventory(): Promise<void> {
  if (MOCK) throw new Error("GET /intake/export.csv -> 404");
  const res = await authFetch(`${API_URL}/intake/export.csv`, { cache: "no-store" });
  if (!res.ok) throw new Error(`GET /intake/export.csv -> ${res.status}`);
  const blob = await res.blob();
  const name = /filename="?([^";]+)"?/.exec(res.headers.get("Content-Disposition") || "")?.[1] || "inventario-de-agentes.csv";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const intakeApi = {
  get: async (id: string): Promise<Intake> => (MOCK ? demo[id] ?? demoFicha(id) : call<Intake>("GET", `/agents/${encodeURIComponent(id)}/intake`)),
  save: async (id: string, purpose: string, data: string[]): Promise<Intake> => {
    if (MOCK) {
      const lvl = data.some((d) => d !== "public") ? "medium" : "low";
      demo[id] = { ...(demo[id] ?? demoFicha(id)), purpose, data: data as Intake["data"], status: "review", exists: true, level: lvl, route: lvl === "low" ? "leader" : "direction", reasons: [lvl === "low" ? "low_only_public" : "data_personal"], can_decide: true };
      return demo[id];
    }
    return call<Intake>("PUT", `/agents/${encodeURIComponent(id)}/intake`, { purpose, data });
  },
  decide: async (id: string, approve: boolean, note: string): Promise<Intake> => {
    if (MOCK) {
      demo[id] = { ...(demo[id] ?? demoFicha(id)), status: approve ? "approved" : "returned", held: false, decision_note: note, can_decide: false };
      return demo[id];
    }
    return call<Intake>("POST", `/agents/${encodeURIComponent(id)}/intake/decision`, { approve, note });
  },
  list: async (): Promise<IntakeList> => (MOCK ? { agents: [], counts: {}, can_export: true } : call<IntakeList>("GET", "/intake")),
};
