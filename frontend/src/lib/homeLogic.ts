// Pure logic of the three levels of home (GET /me/home): person (chat with their agents), department (lead), direction.

export type HomeLevel = "person" | "department" | "direction" | "administration";
export interface HomeView {
  view: "simple" | "full";
  level: HomeLevel;
  agent_id: string;
  agent_ids: string[];
  office_ids: string[];
}

export const FULL_HOME: HomeView = { view: "full", level: "direction", agent_id: "", agent_ids: [], office_ids: [] };

const strings = (x: unknown): string[] => (Array.isArray(x) ? x.filter((s): s is string => typeof s === "string" && s !== "") : []);

/** Reads the answer of /me/home, also from a backend that predates levels (only view + agent_id). Anything odd is the full office. */
export function normalizeHome(raw: unknown): HomeView {
  const h = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const one = typeof h.agent_id === "string" ? h.agent_id : "";
  const ids = strings(h.agent_ids);
  const agent_ids = ids.length ? ids : one ? [one] : [];
  const office_ids = strings(h.office_ids);
  if (h.level === "administration") return { view: "full", level: "administration", agent_id: "", agent_ids: [], office_ids: [] };
  if (h.level === "department" && office_ids.length) return { view: "full", level: "department", agent_id: "", agent_ids: [], office_ids };
  if (h.view === "simple" && agent_ids.length && h.level !== "direction") return { view: "simple", level: "person", agent_id: agent_ids[0], agent_ids, office_ids: [] };
  return { ...FULL_HOME };
}

/** The agent to talk to: the one picked if it is still theirs, else the first. */
export function pickAgent(ids: string[], picked: string): string {
  return picked && ids.includes(picked) ? picked : ids[0] ?? "";
}

/** The department a lead lands on at "/" ("" when the person is not a lead). */
export function leadOffice(h: Pick<HomeView, "level" | "office_ids"> | null | undefined): string {
  return h?.level === "department" ? h.office_ids[0] ?? "" : "";
}

/** The roles the simple employee view has its own example requests for, and the key prefix of each group. */
export const SUGGESTION_ROLES = {
  /** The first four specialties (older keys). */
  simple: ["hr", "sales", "accounting", "legal"],
  /** The specialties of the department packs: operations, customer support, procurement, marketing, IT and the analyst (direction). */
  deptpack: ["operations", "support", "procurement", "marketing", "it_support", "analyst"],
} as const;

/** The four suggestions of the empty chat: the three of the role plus one that fits any department. */
export function chatSuggestionKeys(role: string): string[] {
  return [...suggestionKeys(role), "simple.sug.generic.4"];
}

/** The three i18n keys of the example requests shown to an employee whose agent has this role (generic for any other). */
export function suggestionKeys(role: string): string[] {
  const group = (SUGGESTION_ROLES.simple as readonly string[]).includes(role) ? "simple" : (SUGGESTION_ROLES.deptpack as readonly string[]).includes(role) ? "deptpack" : "";
  const prefix = group ? `${group}.sug.${role}` : "simple.sug.generic";
  return [1, 2, 3].map((i) => `${prefix}.${i}`);
}
