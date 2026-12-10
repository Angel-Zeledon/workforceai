/** Agentes de otras plataformas registrados aquí. Lógica pura (pruebas: extAgentsLogic.test.mjs). Contrato:
 *  backend/internal/api/external_agents.go. El servidor decide quién ve, aprueba y llama; aquí solo se presenta. */
import type { DataCategory, IntakeStatus, OutsideAction, RiskLevel } from "./intakeLogic";

export const ENDPOINT_TYPES = ["a2a", "mcp", "webhook"] as const;
export type EndpointType = (typeof ENDPOINT_TYPES)[number];

export interface ExtAgent {
  id: string;
  office_id: string;
  office_name: string;
  name: string;
  platform: string;
  purpose: string;
  owner_name: string;
  endpoint_type: EndpointType;
  endpoint_url: string;
  has_secret: boolean;
  data: DataCategory[];
  actions: OutsideAction[];
  status: IntakeStatus;
  level: RiskLevel;
  route: "leader" | "direction";
  paused: boolean;
  killed: boolean;
  held: boolean;
  month_spend_usd: number;
  month_calls: number;
  pending_calls: number;
  can_manage: boolean;
  can_decide: boolean;
  can_revive: boolean;
}

export interface ExtList { agents: ExtAgent[]; counts: Partial<Record<IntakeStatus, number>>; can_register: boolean; manage_offices: string[]; can_export: boolean }

export interface ExtDraft {
  name: string; platform: string; office_id: string; endpoint_type: EndpointType; endpoint_url: string; secret: string; tool: string; purpose: string; data: string[];
}

export const emptyDraft = (office = ""): ExtDraft => ({ name: "", platform: "", office_id: office, endpoint_type: "a2a", endpoint_url: "", secret: "", tool: "", purpose: "", data: [] });

/** Qué falta para registrar, o null. El servidor vuelve a comprobarlo (y rechaza direcciones internas). */
export function draftIssue(d: ExtDraft): "name" | "platform" | "office" | "url" | "tool" | "purpose" | "data" | null {
  if (!d.name.trim()) return "name";
  if (!d.platform.trim()) return "platform";
  if (!d.office_id) return "office";
  if (!/^https?:\/\/\S+$/i.test(d.endpoint_url.trim())) return "url";
  if (d.endpoint_type === "mcp" && !d.tool.trim()) return "tool";
  if ([...d.purpose.trim()].length < 10) return "purpose";
  return d.data.length === 0 ? "data" : null;
}

/** Estado que se muestra de un agente externo: clave de i18n. Detenido y pausa mandan sobre la ficha. */
export function extStateKey(a: Pick<ExtAgent, "killed" | "paused" | "status">): string {
  if (a.killed) return "ext.state.killed";
  if (a.paused) return "ext.state.paused";
  if (a.status === "approved") return "ext.state.working";
  if (a.status === "returned") return "ext.state.returned";
  return "ext.state.review";
}

/** Orden del inventario: los que esperan una decisión o llamadas primero, luego por departamento y nombre. */
export function sortExt(list: ExtAgent[]): ExtAgent[] {
  const w = (a: ExtAgent) => (a.can_decide ? 0 : a.pending_calls > 0 ? 1 : 2);
  return [...list].sort((a, b) => w(a) - w(b) || a.office_name.localeCompare(b.office_name) || a.name.localeCompare(b.name));
}

export const usd = (n: number): string => `$${n.toFixed(2)}`;
