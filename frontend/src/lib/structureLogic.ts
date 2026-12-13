/**
 * Pure rules of the structure screens: kinds of person with sponsor and end date, secondary departments (matrix),
 * shared services and project teams (tests: structureLogic.test.mjs).
 * Contract: backend/internal/api/structure.go, internal/membership, internal/projectteams, internal/sharedsvc.
 * The server decides who may do what and checks every rule again; this only decides what to draw and warns early.
 */

export type PersonKind = "employee" | "contractor" | "external" | "auditor";
export const KINDS: PersonKind[] = ["employee", "contractor", "external", "auditor"];
/** Same limits as the server. */
export const MAX_ACCESS_DAYS = 365;
export const MAX_TEAM_DAYS = 730;
/** The sponsor is told this many days before the end. */
export const NOTICE_DAYS = 7;

export interface Profile {
  user_id: string; kind: string; sponsor_id?: string; company?: string; ends_at?: string; updated_at?: string;
  days_left: number; ended: boolean;
}
export interface Affiliation { user_id: string; office_id: string; role: string; title?: string; ends_at?: string }
export interface SharedService { office_id: string; office_name: string; description?: string; enabled_at?: string }
export interface SharedRequester { office_id: string; office_name: string; total: number; open: number; delivered: number }
export interface TeamMember { team_id: string; user_id: string; role: string }
export interface TeamAgent { team_id: string; agent_id: string }
export interface TeamNote { id: string; text: string; created_by?: string; created_at: string }
export interface TeamView {
  id: string; name: string; description?: string; owner_id: string; starts_at: string; ends_at: string; closed_at?: string;
  active: boolean; members: TeamMember[]; agents: TeamAgent[]; mine?: string;
}

/** A non-employee needs a sponsor and an end date; an employee needs neither. */
export const needsSponsor = (kind: string): boolean => kind !== "employee" && KINDS.includes(kind as PersonKind);
/** A guest sees only what was shared with them and leads nothing. */
export const isGuest = (kind: string): boolean => kind === "external" || kind === "auditor";
export const kindKey = (kind: string): string => `struct.kind.${KINDS.includes(kind as PersonKind) ? kind : "employee"}`;

/** "2026-12-09" for a Date, in UTC (the server reads a date as «through the end of that day»). */
export const ymd = (d: Date): string => d.toISOString().slice(0, 10);
export function addDays(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return ymd(d);
}
const daysBetween = (a: string, b: string): number => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400000);

export interface ProfileDraft { kind: string; sponsor_id: string; company: string; ends_at: string }
export const emptyProfileDraft = (): ProfileDraft => ({ kind: "employee", sponsor_id: "", company: "", ends_at: "" });
export function draftOf(p?: Pick<Profile, "kind" | "sponsor_id" | "company" | "ends_at"> | null): ProfileDraft {
  if (!p) return emptyProfileDraft();
  return { kind: p.kind || "employee", sponsor_id: p.sponsor_id ?? "", company: p.company ?? "", ends_at: (p.ends_at ?? "").slice(0, 10) };
}

/** What is missing or wrong before the kind can be saved: the i18n key of the first problem, "" when it can go. */
export function profileProblem(d: ProfileDraft, user: string, today: string): string {
  if (!KINDS.includes(d.kind as PersonKind)) return "struct.err.kind";
  if (d.ends_at && !(d.ends_at > today)) return "struct.err.endPast";
  if (d.kind === "employee") return "";
  if (!d.sponsor_id) return "struct.err.sponsor";
  if (d.sponsor_id === user) return "struct.err.sponsorSelf";
  if (!d.ends_at) return "struct.err.endRequired";
  if (daysBetween(today, d.ends_at) > MAX_ACCESS_DAYS) return "struct.err.endFar";
  return "";
}
/** The body of PUT /members/{user}/profile. A plain employee sends no sponsor and no company. */
export function profileBody(d: ProfileDraft): { kind: string; sponsor_id?: string; company?: string; ends_at?: string } {
  if (d.kind === "employee") return { kind: "employee", ...(d.ends_at ? { ends_at: d.ends_at } : {}) };
  return { kind: d.kind, sponsor_id: d.sponsor_id, ...(d.company.trim() ? { company: d.company.trim() } : {}), ends_at: d.ends_at };
}

export type Tone = "ok" | "warn" | "err" | "mute";
export interface Badge { key: string; vars: Record<string, string | number>; tone: Tone }
/**
 * The «acceso hasta …» badge of a person: nothing for a plain employee with no end; «Acceso terminado» once it ended;
 * a warning in the last NOTICE_DAYS; otherwise the date.
 */
export function accessBadge(p: Pick<Profile, "kind" | "ends_at" | "days_left" | "ended"> | null | undefined): Badge | null {
  if (!p || !p.ends_at) return null;
  const date = p.ends_at.slice(0, 10);
  if (p.ended) return { key: "struct.badge.ended", vars: { date }, tone: "err" };
  if (p.days_left < NOTICE_DAYS) return { key: p.days_left <= 0 ? "struct.badge.today" : "struct.badge.soon", vars: { date, n: p.days_left }, tone: "warn" };
  return { key: "struct.badge.until", vars: { date }, tone: "mute" };
}
/** The kind label is shown only for who is not a plain employee. */
export const showKind = (p: Pick<Profile, "kind"> | null | undefined): boolean => !!p && p.kind !== "" && p.kind !== "employee";

/** Who answers for people, soonest end first; an access that already ended goes first (it may be brought back). */
export function sortSponsored<T extends Pick<Profile, "ended" | "days_left">>(list: T[]): T[] {
  return [...list].sort((a, b) => (a.ended === b.ended ? a.days_left - b.days_left : a.ended ? -1 : 1));
}
/** How many of the people in someone's care need a decision (ended or ending within the notice). */
export const needAttention = (list: Pick<Profile, "ended" | "days_left" | "ends_at">[]): number =>
  list.filter((p) => p.ends_at && (p.ended || p.days_left < NOTICE_DAYS)).length;

/** The new end date a sponsor picks when extending: after the current one (or today if it ended) and within the limit. */
export function extendProblem(current: string | undefined, next: string, today: string): string {
  if (!next) return "struct.err.endRequired";
  if (!(next > today)) return "struct.err.endPast";
  if (current && next <= current.slice(0, 10) && current.slice(0, 10) > today) return "struct.err.extendShorter";
  if (daysBetween(today, next) > MAX_ACCESS_DAYS) return "struct.err.endFar";
  return "";
}
/** The same for a project team (up to two years in one go). */
export function teamExtendProblem(current: string | undefined, next: string, today: string): string {
  if (!next) return "struct.err.teamEnd";
  if (!(next > today)) return "struct.err.teamEndPast";
  if (current && next <= current.slice(0, 10) && current.slice(0, 10) > today) return "struct.err.extendShorter";
  if (daysBetween(today, next) > MAX_TEAM_DAYS) return "struct.err.teamEndFar";
  return "";
}
/** A date suggested for the extension: 30 days after the later of today and the current end. */
export function suggestedExtension(current: string | undefined, today: string): string {
  const base = current && current.slice(0, 10) > today ? current.slice(0, 10) : today;
  return addDays(base, 30);
}

// ---- matrix ----

export interface AffiliationDraft { office_id: string; role: "member" | "lead"; title: string; ends_at: string }
export const emptyAffiliation = (): AffiliationDraft => ({ office_id: "", role: "member", title: "", ends_at: "" });

/** Departments that can still be added as secondary: not the primary one, not one the person already has, never General. */
export function secondaryChoices<T extends { id: string; general?: boolean }>(offices: T[], primary: string, current: Affiliation[]): T[] {
  const have = new Set(current.map((a) => a.office_id));
  return offices.filter((o) => !o.general && o.id !== "general" && o.id !== primary && !have.has(o.id));
}
export function affiliationProblem(d: AffiliationDraft, today: string, guest: boolean): string {
  if (!d.office_id) return "struct.err.office";
  if (d.role === "lead" && guest) return "struct.err.guestLead";
  if (d.ends_at && !(d.ends_at > today)) return "struct.err.endPast";
  return "";
}

// ---- shared services ----

/** The services a department can ask: every service except the ones of the department the person asks from. */
export const askableServices = (services: SharedService[], from: string): SharedService[] => services.filter((s) => s.office_id !== from);

export interface MyRequest { to_office: string; status: string; as_requester: boolean }
export interface ServiceStatus { open: number; delivered: number; rejected: number; total: number }
/** The state of the requests a person's department made to one service (their own side only). */
export function myStatusWith(items: MyRequest[], office: string): ServiceStatus {
  const out: ServiceStatus = { open: 0, delivered: 0, rejected: 0, total: 0 };
  for (const i of items) {
    if (!i.as_requester || i.to_office !== office) continue;
    out.total++;
    if (i.status === "sent" || i.status === "accepted" || i.status === "running") out.open++;
    else if (i.status === "delivered") out.delivered++;
    else if (i.status === "rejected" || i.status === "failed") out.rejected++;
  }
  return out;
}
export const requesterTotals = (rows: SharedRequester[]): { total: number; open: number; delivered: number } =>
  rows.reduce((a, r) => ({ total: a.total + r.total, open: a.open + r.open, delivered: a.delivered + r.delivered }), { total: 0, open: 0, delivered: 0 });
/** Offices the person may mark (or unmark) as a service: the ones they manage, never General, never one that already is. */
export function markableOffices<T extends { id: string; general?: boolean; can_manage?: boolean }>(offices: T[], services: SharedService[]): T[] {
  const marked = new Set(services.map((s) => s.office_id));
  return offices.filter((o) => !o.general && !!o.can_manage && !marked.has(o.id));
}

// ---- project teams ----

export interface TeamDraft { name: string; description: string; ends_at: string; members: string[]; agents: string[] }
export const emptyTeam = (): TeamDraft => ({ name: "", description: "", ends_at: "", members: [], agents: [] });
export function teamProblem(d: TeamDraft, today: string): string {
  if (!d.name.trim()) return "struct.err.teamName";
  if (!d.ends_at) return "struct.err.teamEnd";
  if (!(d.ends_at > today)) return "struct.err.teamEndPast";
  if (daysBetween(today, d.ends_at) > MAX_TEAM_DAYS) return "struct.err.teamEndFar";
  return "";
}
/** Active teams first (soonest end first), then the ended ones (latest end first). */
export function sortTeams(list: TeamView[]): TeamView[] {
  return [...list].sort((a, b) => (a.active === b.active ? (a.active ? a.ends_at.localeCompare(b.ends_at) : b.ends_at.localeCompare(a.ends_at)) : a.active ? -1 : 1));
}
export const isTeamLead = (t: Pick<TeamView, "mine">): boolean => t.mine === "lead";
/** Whole days until the team ends (0 = today; negative = ended). */
export function teamDaysLeft(t: Pick<TeamView, "ends_at">, today: string): number { return daysBetween(today, t.ends_at.slice(0, 10)); }
/** The only lead cannot leave a team without handing it over: the server refuses; the screen warns first. */
export function isLastLead(t: Pick<TeamView, "members">, user: string): boolean {
  const leads = t.members.filter((m) => m.role === "lead");
  return leads.length === 1 && leads[0].user_id === user;
}
/** Agents of the offices the person manages: the ones they can lend to a team. */
export function lendableAgents(offices: { can_manage?: boolean; agents: string[] }[], agents: { id: string; name: string }[]): { id: string; name: string }[] {
  const mine = new Set(offices.filter((o) => o.can_manage).flatMap((o) => o.agents));
  return agents.filter((a) => mine.has(a.id));
}
/** Name of a person from the directory ("—" when unknown: never the raw id). */
export const nameOf = (people: { id: string; name: string }[], id: string): string => people.find((p) => p.id === id)?.name || "—";
