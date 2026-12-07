import { MOCK } from "./config";
import { call } from "./api";
import type { DeskAsked, DeskDoor, DeskQuestion, DeskSettings } from "./deskLogic";

/** Department help desk. Contract: backend/internal/api/desk.go. */

const mock = {
  settings: {} as Record<string, DeskSettings>,
  mine: [] as DeskAsked[],
};
const now = () => new Date().toISOString();
const o = (id: string) => encodeURIComponent(id);

export const deskApi = {
  /** Departments with an open desk (a door; nothing of what is inside). */
  departments: async (): Promise<DeskDoor[]> => (MOCK
    ? Object.values(mock.settings).filter((s) => s.enabled).map((s) => ({ office_id: s.office_id, name: s.office_name }))
    : call<DeskDoor[]>("GET", "/desk/departments")),
  ask: async (officeId: string, text: string): Promise<DeskAsked> => {
    if (MOCK) {
      const s = mock.settings[officeId];
      const q: DeskAsked = { id: `dq_${mock.mine.length + 1}`, office_id: officeId, office_name: s?.office_name ?? officeId, text, status: "escalated", reason: "not_in_docs", cites: [], created_at: now() };
      mock.mine = [q, ...mock.mine];
      return q;
    }
    return call<DeskAsked>("POST", "/desk/questions", { office_id: officeId, text });
  },
  mine: async (): Promise<DeskAsked[]> => (MOCK ? [...mock.mine] : call<DeskAsked[]>("GET", "/desk/questions/mine")),

  settings: async (officeId: string, officeName = ""): Promise<DeskSettings> => {
    if (MOCK) return mock.settings[officeId] ?? { office_id: officeId, office_name: officeName, enabled: false, agent_id: "", paths: [], folder: "", can_manage: true, can_answer: true, waiting: 0 };
    return call<DeskSettings>("GET", `/offices/${o(officeId)}/desk`);
  },
  save: async (officeId: string, v: { enabled: boolean; agent_id: string; paths: string[] }, officeName = ""): Promise<DeskSettings> => {
    if (MOCK) {
      const s: DeskSettings = { office_id: officeId, office_name: officeName, enabled: v.enabled, agent_id: v.agent_id, paths: v.paths, folder: v.enabled ? `/Offices/${officeName}/Publicado para la ventanilla` : "", can_manage: true, can_answer: true, waiting: 0 };
      mock.settings[officeId] = s;
      return s;
    }
    return call<DeskSettings>("PUT", `/offices/${o(officeId)}/desk`, v);
  },
  questions: async (officeId: string, status = ""): Promise<DeskQuestion[]> => (MOCK ? [] : call<DeskQuestion[]>("GET", `/offices/${o(officeId)}/desk/questions${status ? `?status=${encodeURIComponent(status)}` : ""}`)),
  answer: async (officeId: string, id: string, text: string): Promise<DeskQuestion> => call<DeskQuestion>("POST", `/offices/${o(officeId)}/desk/questions/${o(id)}/answer`, { text }),
  wrong: async (officeId: string, id: string, note: string, makeCase: boolean): Promise<DeskQuestion> => call<DeskQuestion>("POST", `/offices/${o(officeId)}/desk/questions/${o(id)}/wrong`, { note, make_case: makeCase }),
};
