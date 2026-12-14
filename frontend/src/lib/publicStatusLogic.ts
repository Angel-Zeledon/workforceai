/**
 * Public status page (/estado). Pure: turns what GET /status returns (or the lack of it) into what the page shows.
 * The page never shows an error text, a host or a version: a component is "operational", "degraded" or "down".
 */

export type ComponentState = "operational" | "degraded" | "down" | "unknown";

export interface StatusComponent { id: string; name: string; state: ComponentState }
export interface StatusIncident {
  id: string; title: string; body: string;
  impact: "minor" | "major" | "critical" | "maintenance";
  state: "investigating" | "identified" | "monitoring" | "resolved";
  components: string[]; started_at: string; updated_at: string; resolved_at?: string;
}
export interface PublicStatus { updatedAt: string; overall: ComponentState; components: StatusComponent[]; incidents: StatusIncident[] }

const STATES: ComponentState[] = ["operational", "degraded", "down"];
const IMPACTS = ["minor", "major", "critical", "maintenance"];
const INC_STATES = ["investigating", "identified", "monitoring", "resolved"];
const str = (v: unknown) => (typeof v === "string" ? v : "");

/** The components the page always lists, in this order, with the i18n key of their name. A missing one shows as unknown. */
export const COMPONENT_IDS = ["app", "api", "runtime", "database"] as const;

/** Reads the server's answer defensively: anything unexpected becomes "unknown", never a thrown error. */
export function normalizeStatus(raw: unknown): PublicStatus {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const list = Array.isArray(r.components) ? r.components : [];
  const byId = new Map<string, StatusComponent>();
  for (const c of list) {
    const o = (c && typeof c === "object" ? c : {}) as Record<string, unknown>;
    const id = str(o.id);
    if (!id) continue;
    byId.set(id, { id, name: str(o.name), state: STATES.includes(o.state as ComponentState) ? (o.state as ComponentState) : "unknown" });
  }
  const components: StatusComponent[] = COMPONENT_IDS.map((id) => byId.get(id) ?? { id, name: "", state: "unknown" });
  const incidents: StatusIncident[] = (Array.isArray(r.incidents) ? r.incidents : []).flatMap((i) => {
    const o = (i && typeof i === "object" ? i : {}) as Record<string, unknown>;
    if (!str(o.id) || !str(o.title)) return [];
    return [{
      id: str(o.id), title: str(o.title), body: str(o.body),
      impact: (IMPACTS.includes(str(o.impact)) ? str(o.impact) : "minor") as StatusIncident["impact"],
      state: (INC_STATES.includes(str(o.state)) ? str(o.state) : "investigating") as StatusIncident["state"],
      components: Array.isArray(o.components) ? o.components.filter((x): x is string => typeof x === "string") : [],
      started_at: str(o.started_at), updated_at: str(o.updated_at), resolved_at: str(o.resolved_at) || undefined,
    }];
  });
  const overall = STATES.includes(r.overall as ComponentState) ? (r.overall as ComponentState) : worst(components);
  return { updatedAt: str(r.updated_at), overall, components, incidents };
}

/** The worst state among components; "unknown" when none could be read. */
export function worst(cs: StatusComponent[]): ComponentState {
  if (cs.every((c) => c.state === "unknown")) return "unknown";
  if (cs.some((c) => c.state === "down")) return "down";
  if (cs.some((c) => c.state === "degraded")) return "degraded";
  return cs.some((c) => c.state === "unknown") ? "degraded" : "operational";
}

/** What the page shows when the status request itself failed: the API is down (it did not answer), the rest is unknown. */
export function unreachable(): PublicStatus {
  const components: StatusComponent[] = COMPONENT_IDS.map((id) => ({ id, name: "", state: id === "api" ? "down" : "unknown" }));
  return { updatedAt: "", overall: "down", components, incidents: [] };
}

export const openIncidents = (s: PublicStatus) => s.incidents.filter((i) => i.state !== "resolved");
export const pastIncidents = (s: PublicStatus) => s.incidents.filter((i) => i.state === "resolved");
