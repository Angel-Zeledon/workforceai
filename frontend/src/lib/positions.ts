import { call } from "./api";
import { errorText } from "./errors";
import type { DeleteImpact } from "./openPositionsLogic";
import { errorKey, type Bounds, type Impact, type LibraryEntry, type Position, type Template } from "./positionsLogic";

export type { Bounds, Change, FolderLoss, Impact, Level, LibraryEntry, Position, Template } from "./positionsLogic";

/** Positions inside a department. Contract: docs/architecture/08-api.md (positions) — /api/v1/offices/{id}/positions
 * and /agents/{id}/position. Errors carry `code` (ApiError.code): show them with positionsLogic.errorKey, never raw. */

export interface PositionsView {
  office: { id: string; name: string; folder_path: string };
  can_manage: boolean;
  positions: Position[];
  /** the agents of the department; position_id "" = none */
  agents: { id: string; name: string; position_id: string }[];
  /** the skills a position of this department may carry */
  skills: { id: string; name: string; description: string; office_id: string }[];
  bounds: Bounds;
}
export interface TemplateProposal { key: Exclude<Template, "">; proposal: { reports_to: string; skills: string[]; library: LibraryEntry[] } }
/** What a person sets on a position. The limits are optional on the wire (omitted = keep); the editor always sends them. */
export interface PositionLimitsBody {
  capacity?: number; suggested_specialty?: string; autonomy_ceiling?: string; spend_cap_usd?: number; default_level?: string; default_tone?: string;
}
export interface PositionBody extends PositionLimitsBody { name: string; reports_to?: string; skills?: string[]; library?: LibraryEntry[]; template?: Template }
export interface AgentPosition {
  position: Position | null; office_id: string; office_name: string; can_manage: boolean;
  positions: { id: string; name: string; reports_to: string }[];
}

const enc = encodeURIComponent;
const base = (office: string) => `/offices/${enc(office)}/positions`;

export const positionsApi = {
  list: (office: string) => call<PositionsView>("GET", base(office)),
  templates: async (office: string) => {
    const r = await call<{ templates: TemplateProposal[] }>("GET", `${base(office)}/templates`);
    return Array.isArray(r?.templates) ? r.templates : [];
  },
  create: (office: string, b: PositionBody) => call<Position>("POST", base(office), b),
  /** `dry_run: true` saves nothing: it only says what the subordinates would lose. */
  update: (office: string, id: string, b: { name: string; reports_to: string; skills: string[]; library: LibraryEntry[]; dry_run?: boolean } & PositionLimitsBody) =>
    call<{ position: Position; impact: Impact; agent_impact?: unknown }>("PUT", `${base(office)}/${enc(id)}`, b),
  /** A position with holders needs `moveTo` (another position of the department or "none"); `dryRun` only says what they lose. */
  remove: (office: string, id: string, o: { moveTo?: string; dryRun?: boolean } = {}) => {
    const q = new URLSearchParams();
    if (o.moveTo) q.set("move_to", o.moveTo);
    if (o.dryRun) q.set("dry_run", "1");
    const qs = q.toString();
    return call<{ ok: boolean; impact: DeleteImpact; dry_run: boolean }>("DELETE", `${base(office)}/${enc(id)}${qs ? "?" + qs : ""}`);
  },
};

export const agentPositionApi = {
  get: (agent: string) => call<AgentPosition>("GET", `/agents/${enc(agent)}/position`),
  set: (agent: string, position_id: string) => call<AgentPosition>("PUT", `/agents/${enc(agent)}/position`, { position_id }),
  clear: (agent: string) => call<AgentPosition>("DELETE", `/agents/${enc(agent)}/position`),
};


/** The sentence to show for a refused call (never the raw code or message). `t` is the screen's translator. */
export function positionError(e: unknown, t: (key: string) => string): string {
  const x = e as { code?: string; status?: number } | null;
  const key = errorKey(x?.code, x?.status);
  // a refusal of the positions rules has its own sentence; anything else (network, session, a server failure) goes
  // through the app's central translator (lib/errors.ts), which never shows a code or an exception's text
  return key === "pos.err.generic" ? errorText(e) : t(key);
}
