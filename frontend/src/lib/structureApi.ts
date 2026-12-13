/** Client of the company structure beyond the department tree: kinds of person, secondary departments, shared services
 *  and project teams. Contract: backend/internal/api/structure.go. The server decides who may do what; this only calls. */
import { call } from "./api";
import type { Affiliation, Profile, SharedService, SharedRequester, TeamNote, TeamView } from "./structureLogic";

const enc = encodeURIComponent;

export const structureApi = {
  // people: kinds, sponsors, end dates
  profiles: () => call<Profile[]>("GET", "/members/profiles"),
  sponsored: () => call<Profile[]>("GET", "/members/sponsored"),
  setProfile: (user: string, b: { kind: string; sponsor_id?: string; company?: string; ends_at?: string }) => call<Profile>("PUT", `/members/${enc(user)}/profile`, b),
  removeProfile: (user: string) => call<void>("DELETE", `/members/${enc(user)}/profile`),
  extend: (user: string, endsAt: string) => call<Profile>("POST", `/members/${enc(user)}/extend`, { ends_at: endsAt }),
  // matrix
  affiliations: (user: string) => call<Affiliation[]>("GET", `/members/${enc(user)}/affiliations`),
  setSecondary: (user: string, office: string, b: { role: string; title?: string; ends_at?: string }) => call<Affiliation>("PUT", `/members/${enc(user)}/secondary/${enc(office)}`, b),
  endSecondary: (user: string, office: string) => call<void>("DELETE", `/members/${enc(user)}/secondary/${enc(office)}`),
  // shared services
  services: () => call<SharedService[]>("GET", "/shared-services"),
  enableService: (office: string, description: string) => call<SharedService>("PUT", `/shared-services/${enc(office)}`, { description }),
  disableService: (office: string) => call<void>("DELETE", `/shared-services/${enc(office)}`),
  requesters: (office: string) => call<SharedRequester[]>("GET", `/shared-services/${enc(office)}/requesters`),
  // project teams
  teams: () => call<TeamView[]>("GET", "/project-teams"),
  createTeam: (b: { name: string; description: string; ends_at: string }) => call<TeamView>("POST", "/project-teams", b),
  addTeamMember: (team: string, user: string, role: string) => call("POST", `/project-teams/${enc(team)}/members`, { user_id: user, role }),
  removeTeamMember: (team: string, user: string) => call<void>("DELETE", `/project-teams/${enc(team)}/members/${enc(user)}`),
  extendTeam: (team: string, endsAt: string) => call<TeamView>("POST", `/project-teams/${enc(team)}/extend`, { ends_at: endsAt }),
  closeTeam: (team: string) => call<TeamView>("POST", `/project-teams/${enc(team)}/close`, {}),
  lendAgent: (team: string, agent: string) => call("POST", `/project-teams/${enc(team)}/agents/${enc(agent)}`, {}),
  recallAgent: (team: string, agent: string) => call<void>("DELETE", `/project-teams/${enc(team)}/agents/${enc(agent)}`),
  notes: (team: string) => call<TeamNote[]>("GET", `/project-teams/${enc(team)}/notes`),
  addNote: (team: string, text: string) => call<TeamNote>("POST", `/project-teams/${enc(team)}/notes`, { text }),
  // who is who (names for the pickers)
  directory: () => call<{ people: { id: string; name: string; role: string }[]; agents: { id: string; name: string }[]; self: string }>("GET", "/people-chat/directory"),
};
