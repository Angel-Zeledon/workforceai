import { call } from "./api";
import { MOCK } from "./config";
import { retireBody, type RetireForm, type RetirePreview, type RetiredAgent } from "./agentLifecycleLogic";

/** Contract: backend/internal/api/agent_lifecycle.go. The demo has no retirement: nothing is offered there. */
export const agentLifecycleApi = {
  preview: (id: string): Promise<RetirePreview> => call<RetirePreview>("GET", `/agents/${encodeURIComponent(id)}/retire-preview`),
  retire: (id: string, f: RetireForm): Promise<RetiredAgent> => call<RetiredAgent>("POST", `/agents/${encodeURIComponent(id)}/retire`, retireBody(f)),
  retired: (): Promise<RetiredAgent[]> => (MOCK ? Promise.resolve([]) : call<{ agents: RetiredAgent[] }>("GET", "/agents/retired").then((r) => r.agents)),
  rehire: (id: string) => call<{ memory_kept: boolean; position_back: boolean }>("POST", `/agents/${encodeURIComponent(id)}/rehire`, {}),
};
