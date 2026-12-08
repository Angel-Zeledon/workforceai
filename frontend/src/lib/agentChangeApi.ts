import { MOCK } from "./config";
import { call } from "./api";
import { unseenOf, type ChangeRequest, type MyChanges } from "./agentChangeLogic";

/** "Pedir un cambio a mi agente". Contract: backend/internal/api/agent_change.go. */

// Demo (dev:mock): the requests live while the page lives; the leader's answer is not simulated.
let demo: ChangeRequest[] = [];

export const agentChangeApi = {
  /** The employee asks for a change in an agent: it lands in "Te necesitan" of the agent's responsible. */
  ask: async (agentId: string, text: string): Promise<void> => {
    if (MOCK) {
      demo = [{ id: `ac_${demo.length + 1}`, agent_id: agentId, agent_name: "", text: text.trim(), status: "pending", seen: true, created_at: new Date().toISOString() }, ...demo];
      return;
    }
    await call("POST", "/agent-changes", { agent_id: agentId, text });
  },
  /** My requests, newest first, with the answers. */
  mine: async (): Promise<MyChanges> => (MOCK ? { requests: [...demo], unseen: unseenOf(demo) } : call<MyChanges>("GET", "/agent-changes/mine")),
  /** I read the answers. */
  seen: async (): Promise<void> => {
    if (MOCK) { demo = demo.map((r) => ({ ...r, seen: true })); return; }
    await call("PUT", "/agent-changes/mine/seen");
  },
  /** The responsible (or the leader, or the direction) answers from "Te necesitan". */
  done: async (id: string, note: string): Promise<void> => { if (!MOCK) await call("POST", `/agent-changes/${encodeURIComponent(id)}/done`, { note }); },
  decline: async (id: string, note: string): Promise<void> => { if (!MOCK) await call("POST", `/agent-changes/${encodeURIComponent(id)}/decline`, { note }); },
};
