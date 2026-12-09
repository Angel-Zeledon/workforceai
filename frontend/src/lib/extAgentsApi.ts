import { MOCK } from "./config";
import { call } from "./api";
import type { ExtAgent, ExtDraft, ExtList } from "./extAgentsLogic";

/** Agentes de otras plataformas. Contrato: backend/internal/api/external_agents.go. */
const enc = encodeURIComponent;
const empty: ExtList = { agents: [], counts: {}, can_register: false, manage_offices: [], can_export: false };

export const extAgentsApi = {
  list: async (): Promise<ExtList> => (MOCK ? empty : call<ExtList>("GET", "/external-agents")),
  register: async (d: ExtDraft, actions: string[] = []): Promise<void> => {
    if (MOCK) return;
    await call("POST", "/external-agents", {
      office_id: d.office_id, name: d.name.trim(), platform: d.platform.trim(), purpose: d.purpose.trim(), endpoint_type: d.endpoint_type,
      endpoint_url: d.endpoint_url.trim(), ...(d.endpoint_type === "mcp" ? { tool: d.tool.trim() } : {}), data: d.data, actions, ...(d.secret ? { auth: { kind: "bearer", secret: d.secret } } : {}),
    });
  },
  decide: async (id: string, approve: boolean, note: string): Promise<void> => { if (!MOCK) await call("POST", `/external-agents/${enc(id)}/decision`, { approve, note }); },
  pause: async (id: string, paused: boolean): Promise<void> => { if (!MOCK) await call("POST", `/external-agents/${enc(id)}/pause`, { paused }); },
  kill: async (id: string): Promise<void> => { if (!MOCK) await call("POST", `/external-agents/${enc(id)}/kill`, {}); },
  revive: async (id: string): Promise<void> => { if (!MOCK) await call("POST", `/external-agents/${enc(id)}/revive`, {}); },
};
export type { ExtAgent };
