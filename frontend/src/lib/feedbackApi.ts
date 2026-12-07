/** Client of the thumb of usefulness (backend/internal/api/feedback.go). In mock mode a small in-memory version answers. */
import { call } from "./api";
import { MOCK } from "./config";
import type { AgentFeedback, MyVote, Utility, VoteReason, VoteValue } from "./feedbackLogic";

const enc = encodeURIComponent;

export interface DepartmentUtility extends Utility { office_id: string; name: string }

const real = {
  mine: async (conv: string): Promise<MyVote[]> => (await call<{ votes: MyVote[] }>("GET", `/conversations/${enc(conv)}/feedback`)).votes ?? [],
  vote: (conv: string, msg: string, value: VoteValue, reason = "", comment = "") =>
    call<unknown>("PUT", `/conversations/${enc(conv)}/messages/${enc(msg)}/feedback`, { value, reason, comment }),
  remove: (conv: string, msg: string) => call<unknown>("DELETE", `/conversations/${enc(conv)}/messages/${enc(msg)}/feedback`),
  agent: (id: string) => call<AgentFeedback>("GET", `/agents/${enc(id)}/feedback`),
  toCase: (id: string, vote: string) => call<unknown>("POST", `/agents/${enc(id)}/feedback/${enc(vote)}/case`, {}),
  departments: async (): Promise<DepartmentUtility[]> => (await call<{ departments: DepartmentUtility[] }>("GET", "/feedback/departments")).departments ?? [],
};

function mockFeedback(): typeof real {
  const votes = new Map<string, MyVote & { conv: string }>();
  const sample: AgentFeedback = {
    agent_id: "mock", window_days: 30,
    utility: { votes: 14, up: 11, down: 3, useful_pct: 79, reasons: [{ reason: "incomplete", count: 2 }, { reason: "incorrect", count: 1 }] },
    can_see_comments: true,
    items: [
      { id: "fb_1", reason: "incomplete", comment: "Faltó citar la cláusula de rescisión.", created_at: new Date(Date.now() - 86400_000).toISOString(), convertible: true },
      { id: "fb_2", reason: "incorrect", comment: "", created_at: new Date(Date.now() - 3 * 86400_000).toISOString(), convertible: true },
    ],
  };
  return {
    mine: async (conv) => [...votes.values()].filter((v) => v.conv === conv),
    vote: async (conv, msg, value, reason = "", comment = "") => { votes.set(msg, { conv, message_id: msg, value, reason: reason as VoteReason | "", comment }); return {}; },
    remove: async (_c, msg) => { votes.delete(msg); return {}; },
    agent: async (id) => ({ ...sample, agent_id: id }),
    toCase: async (_id, vote) => { sample.items = sample.items.map((i) => (i.id === vote ? { ...i, convertible: false, case_id: "etc_mock" } : i)); return {}; },
    departments: async () => [{ office_id: "legal", name: "Legal", ...sample.utility }],
  };
}

export const feedbackApi: typeof real = MOCK ? mockFeedback() : real;
