import { call } from "./api";
import { MOCK } from "./config";
import { NO_DELEGATION, type LeadDelegation, type AccessInput, type AccessView, type DirectoryEntry, type UnownedAgent, type NoteScope, type OfficeView, type OfficeVisibility, type OfficesResponse, type TeamNote } from "./officesLogic";

/** Contract: backend/internal/api/offices.go, offices_agents.go and offices_notes.go (E2 "Oficinas", /api/v1). */

/** Demo: the offices and the agents' base offices come from lib/mock/agent-offices-mock.ts. */
async function mockList(): Promise<OfficesResponse> {
  const [{ mockBackend }, { mockOfficeWorld }] = await Promise.all([import("./mock/engine"), import("./mock/agent-offices-mock")]);
  return mockOfficeWorld.offices(mockBackend.agentList().map((a) => a.id));
}
async function mockDirectory(): Promise<DirectoryEntry[]> {
  const [{ mockBackend }, { mockOfficeWorld }] = await Promise.all([import("./mock/engine"), import("./mock/agent-offices-mock")]);
  return mockOfficeWorld.directory(mockBackend.agentList()).map(withResp);
}

async function mockAccess(agent: string): Promise<AccessView> {
  const e = (await mockDirectory()).find((x) => x.id === agent);
  if (!e) throw new Error(`GET /agents/${agent}/access -> 404`);
  return e;
}
async function mockSetAccess(agent: string, b: AccessInput): Promise<AccessView> {
  const { mockOfficeWorld } = await import("./mock/agent-offices-mock");
  const cur = await mockAccess(agent);
  const office = b.owner_kind === "office" && b.owner_id ? b.owner_id : cur.office_id;
  mockOfficeWorld.setBase(agent, office, b.visibility ?? cur.visibility, b.shares ?? cur.shares);
  return mockAccess(agent);
}

const mockResp: Record<string, string> = {};
function withResp<T extends { id: string }>(e: T): T & Pick<AccessView, "responsible_id" | "responsible_name" | "responsible_missing" | "can_set_responsible"> {
  const id = mockResp[e.id] ?? "u_marta";
  const name = id === "u_marta" ? "Marta Soto" : id === "u_legal" ? "Rodrigo Pineda" : id === "demo" ? "Tú" : id;
  return { ...e, responsible_id: id, responsible_name: name, responsible_missing: false, can_set_responsible: true };
}
async function mockSetResponsible(agent: string, user: string): Promise<AccessView> {
  mockResp[agent] = user;
  return mockAccess(agent);
}
// Demo: what the direction delegated lives in memory for the session.
let mockDelegation: LeadDelegation = { ...NO_DELEGATION };

export const officesApi = {
  delegation: (): Promise<LeadDelegation> => (MOCK ? Promise.resolve({ ...mockDelegation }) : call<LeadDelegation>("GET", "/org/delegation")),
  setDelegation: (d: LeadDelegation): Promise<LeadDelegation> => {
    if (MOCK) { mockDelegation = { ...d }; return Promise.resolve({ ...mockDelegation }); }
    return call<LeadDelegation>("PUT", "/org/delegation", d);
  },
  list: (): Promise<OfficesResponse> => (MOCK ? mockList().then((r) => ({ ...r, delegation: { ...mockDelegation } })) : call<OfficesResponse>("GET", "/offices")),
  enable: (department_id: string, visibility: OfficeVisibility) => call<OfficeView>("POST", "/offices", { department_id, visibility }),
  setVisibility: (id: string, visibility: OfficeVisibility) => call<OfficeView>("PUT", `/offices/${encodeURIComponent(id)}`, { visibility }),
  /** A sub-department under an office (General = a department of the first level). The server decides who may. */
  createChild: (parent: string, name: string, visibility: OfficeVisibility) => call<OfficeView>("POST", `/offices/${encodeURIComponent(parent)}/children`, { name, visibility }),
  /** Moves an office, with everything under it, under another one ("" = the first level). */
  move: (id: string, parent_id: string) => call<OfficeView | void>("POST", `/offices/${encodeURIComponent(id)}/move`, { parent_id }),
  disable: (id: string) => call<void>("DELETE", `/offices/${encodeURIComponent(id)}`),
  setMember: (id: string, user: string, role: "lead" | "member") => call<OfficeView>("PUT", `/offices/${encodeURIComponent(id)}/members/${encodeURIComponent(user)}`, { role }),
  removeMember: (id: string, user: string) => call<OfficeView>("DELETE", `/offices/${encodeURIComponent(id)}/members/${encodeURIComponent(user)}`),

  directory: (): Promise<{ agents: DirectoryEntry[]; restricted: boolean }> =>
    (MOCK ? mockDirectory().then((agents) => ({ agents, restricted: false })) : call("GET", "/agents/directory")),
  access: (agent: string) => (MOCK ? mockAccess(agent) : call<AccessView>("GET", `/agents/${encodeURIComponent(agent)}/access`)),
  setAccess: (agent: string, b: AccessInput) => (MOCK ? mockSetAccess(agent, b) : call<AccessView>("PUT", `/agents/${encodeURIComponent(agent)}/access`, b)),

  /** Who answers for an agent: only the direction and the leader of its office (the server decides). */
  setResponsible: (agent: string, user_id: string) => (MOCK ? mockSetResponsible(agent, user_id) : call<AccessView>("PUT", `/agents/${encodeURIComponent(agent)}/responsible`, { user_id })),
  unowned: (): Promise<UnownedAgent[]> => (MOCK ? Promise.resolve([]) : call<{ agents: UnownedAgent[] }>("GET", "/agents/unowned").then((r) => r.agents)),

  notes: (scope: NoteScope, ref = ""): Promise<{ notes: TeamNote[]; can_write: boolean; can_promote: boolean }> =>
    (MOCK ? Promise.resolve({ notes: [], can_write: true, can_promote: false })
      : call("GET", `/memory/notes?scope=${scope}&ref=${encodeURIComponent(ref)}`)),
  addNote: (scope: NoteScope, ref: string, text: string) => call<TeamNote>("POST", "/memory/notes", { scope, ref, text }),
  deleteNote: (id: string) => call<void>("DELETE", `/memory/notes/${encodeURIComponent(id)}`),
  promote: (id: string) => call<TeamNote>("POST", `/memory/notes/${encodeURIComponent(id)}/promote`, {}),
};
