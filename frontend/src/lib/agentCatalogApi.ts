/**
 * Client of the company catalog of agents (backend/internal/api/agent_catalog.go). In mock mode
 * (NEXT_PUBLIC_MOCK=true) a small in-memory version answers, with a published agent, one waiting for review and one in review.
 */
import { call } from "./api";
import { MOCK } from "./config";
import type { CatItem, CatalogData } from "./agentCatalogLogic";

export type { CatItem, CatalogData } from "./agentCatalogLogic";

const enc = encodeURIComponent;

const real = {
  list: () => call<CatalogData>("GET", "/agent-catalog"),
  propose: (agentId: string, summary: string) => call<CatItem>("POST", `/agents/${enc(agentId)}/catalog-proposal`, { summary }),
  approve: (id: string, note = "") => call<CatItem>("POST", `/agent-catalog/${enc(id)}/approve`, { note }),
  reject: (id: string, note = "") => call<CatItem>("POST", `/agent-catalog/${enc(id)}/reject`, { note }),
  withdraw: (id: string, note = "") => call<CatItem>("POST", `/agent-catalog/${enc(id)}/withdraw`, { note }),
  resubmit: (id: string) => call<CatItem>("POST", `/agent-catalog/${enc(id)}/resubmit`, {}),
  use: (id: string, officeId: string) => call<{ agent: { id: string; name: string }; office_id: string }>("POST", `/agent-catalog/${enc(id)}/use`, { office_id: officeId }),
};

function mockCatalog(): typeof real {
  const at = "2026-12-01T10:00:00Z";
  const base = { review_reasons: [], decided_by_name: "", decided_at: "", note: "", used_by: [], can_review: false, can_withdraw: true, can_resubmit: false, can_use: true, test_at: at, proposed_at: at };
  let items: CatItem[] = [
    { ...base, id: "cat_1", source_agent_id: "legal", source_role: "legal_assistant", name: "Valeria", title: "Asistente legal", status: "published",
      summary: "Revisa contratos tipo y marca las cláusulas que se apartan de la plantilla de la empresa.", office_id: "legal", office_name: "Legal",
      owners: [{ user_id: "u1", name: "Ana Torres" }], test_score: 100, test_passed: 5, test_total: 5, proposed_by: "u1", proposed_by_name: "Ana Torres",
      decided_by_name: "Dirección", decided_at: at, used_by: [{ office_id: "ventas", office_name: "Ventas", agent_id: "legal_2", at }] },
    { ...base, id: "cat_2", source_agent_id: "hr", source_role: "hr_assistant", name: "Rosa", title: "Asistente de RR. HH.", status: "in_review",
      summary: "Responde dudas de vacaciones, permisos y beneficios con la política vigente.", office_id: "rrhh", office_name: "RR. HH.",
      owners: [{ user_id: "u2", name: "Carla Ruiz" }], test_score: 100, test_passed: 4, test_total: 4, proposed_by: "u2", proposed_by_name: "Carla Ruiz",
      review_reasons: ["config_changed"], can_use: false, can_resubmit: true },
    { ...base, id: "cat_3", source_agent_id: "sales", source_role: "sales", name: "Marco", title: "Ejecutivo de ventas", status: "pending",
      summary: "Prepara propuestas comerciales con los precios y descuentos autorizados.", office_id: "ventas", office_name: "Ventas",
      owners: [{ user_id: "u3", name: "Beto Díaz" }], test_score: 100, test_passed: 3, test_total: 3, proposed_by: "u3", proposed_by_name: "Beto Díaz",
      can_review: true, can_use: false },
  ];
  const put = (id: string, patch: Partial<CatItem>) => { items = items.map((i) => (i.id === id ? { ...i, ...patch } : i)); return items.find((i) => i.id === id)!; };
  return {
    list: async () => ({ items, can_review: true, min_cases: 3,
      offices: [{ id: "ventas", name: "Ventas" }, { id: "contabilidad", name: "Contabilidad" }],
      proposable: [{ agent_id: "accounting", name: "Lucía", title: "Contadora", office_id: "contabilidad", office_name: "Contabilidad", listed: false }] }),
    propose: async (agentId, summary) => {
      const it: CatItem = { ...base, id: `cat_${items.length + 1}`, source_agent_id: agentId, source_role: agentId, name: "Lucía", title: "Contadora", status: "pending", summary,
        office_id: "contabilidad", office_name: "Contabilidad", owners: [], test_score: 100, test_passed: 3, test_total: 3, proposed_by: "me", proposed_by_name: "Tú", can_use: false };
      items = [it, ...items];
      return it;
    },
    approve: async (id) => put(id, { status: "published", can_review: false, can_use: true, decided_by_name: "Dirección", decided_at: at }),
    reject: async (id, note = "") => put(id, { status: "rejected", can_review: false, can_use: false, note, can_resubmit: true }),
    withdraw: async (id) => put(id, { status: "withdrawn", can_use: false, can_withdraw: false, can_resubmit: true }),
    resubmit: async (id) => put(id, { status: "pending", review_reasons: [], can_resubmit: false, can_withdraw: true }),
    use: async (id, officeId) => {
      const it = items.find((i) => i.id === id)!;
      put(id, { used_by: [...it.used_by, { office_id: officeId, office_name: officeId === "ventas" ? "Ventas" : "Contabilidad", agent_id: "new", at }] });
      return { agent: { id: "new", name: it.name }, office_id: officeId };
    },
  };
}

export const agentCatalogApi: typeof real = MOCK ? mockCatalog() : real;
