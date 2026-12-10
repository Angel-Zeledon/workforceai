/** La ficha del agente: lo que una empresa necesita antes de que un agente trabaje de verdad. Lógica pura (pruebas:
 *  intakeLogic.test.mjs). Contrato: backend/internal/api/agent_intake.go. El servidor calcula el nivel de riesgo y decide
 *  quién aprueba; aquí solo se presenta y se adelanta lo que se sabe antes de contratar. */

export const DATA_CATEGORIES = ["personal_employees", "personal_customers", "financial", "confidential", "people_decisions", "public"] as const;
export type DataCategory = (typeof DATA_CATEGORIES)[number];
export type OutsideAction = "pay" | "sign" | "send" | "change_records";
export type RiskLevel = "low" | "medium" | "high";
export type IntakeStatus = "pending" | "review" | "returned" | "approved";

export const PURPOSE_MIN = 10;
export const PURPOSE_MAX = 600;

export interface IntakeSystem { connection_id: string; label: string; provider: string; actions: OutsideAction[] }

/** La ficha tal como la entrega GET /agents/{id}/intake. */
export interface Intake {
  agent_id: string;
  agent_name: string;
  office_id: string;
  office_name: string;
  responsible: string;
  purpose: string;
  data: DataCategory[];
  status: IntakeStatus;
  /** riesgo bajo que entró solo («registro»): trabaja y el líder del departamento aún no lo ha visto */
  registered: boolean;
  /** el agente existía antes de la ficha: sigue trabajando mientras se completa */
  legacy: boolean;
  /** alguna vez se abrió una ficha (false: «ficha pendiente» de un agente anterior) */
  exists: boolean;
  /** trabaja solo en prueba ahora mismo */
  held: boolean;
  systems: IntakeSystem[];
  actions: OutsideAction[];
  level: RiskLevel;
  reasons: string[];
  route: "leader" | "direction";
  review_reason?: "first" | "changed" | "";
  decision_note?: string;
  decided_by?: string;
  decided_at?: string;
  can_edit: boolean;
  can_decide: boolean;
  /** quien la contrató la aprueba porque nadie más puede: debe escribir el motivo */
  sole_approver?: boolean;
  /** ya fue aprobada así (la dirección la ve marcada) */
  self_approved?: boolean;
}

export interface IntakeRow { agent_id: string; agent_name: string; office_id: string; office_name: string; status: IntakeStatus; exists: boolean; held: boolean; level: RiskLevel | ""; can_decide: boolean }
export interface IntakeList { agents: IntakeRow[]; counts: Partial<Record<IntakeStatus, number>>; can_export: boolean }

export const toggleData = (data: string[], c: string): string[] => (data.includes(c) ? data.filter((x) => x !== c) : DATA_CATEGORIES.filter((k) => k === c || data.includes(k)));

/** Qué falta para enviar la ficha, o null. */
export function ficheIssue(purpose: string, data: string[]): "purpose" | "data" | null {
  const n = [...purpose.trim()].length;
  if (n < PURPOSE_MIN || n > PURPOSE_MAX) return "purpose";
  return data.length === 0 ? "data" : null;
}

/** Nivel de riesgo que ya se sabe al contratar: sin conexiones el agente no hace nada fuera de la plataforma, así que es
 *  bajo, lleve los datos que lleve; el servidor lo sube cuando una conexión envíe, pague, firme o cambie registros. La
 *  excepción es «decisiones sobre personas» (selección, crédito, desempeño, disciplina): siempre es alto, como en el
 *  servidor (intake.Assess). */
export function previewLevel(data: string[]): RiskLevel {
  return data.includes("people_decisions") ? "high" : "low";
}

/** Quién aprueba un nivel: el líder del departamento (riesgo bajo) o la dirección. */
export const approverOf = (level: RiskLevel): "leader" | "direction" => (level === "low" ? "leader" : "direction");

/** Etiqueta del estado en la ficha: clave de i18n. */
export function statusKey(i: Pick<Intake, "status" | "exists" | "held" | "legacy"> & { registered?: boolean }): string {
  if (!i.exists) return "intake.status.none";
  if (i.status === "approved" && i.registered) return "intake.status.registered";
  if (i.status === "approved") return "intake.status.approved";
  if (i.status === "returned") return "intake.status.returned";
  if (i.status === "review") return i.held ? "intake.status.review.test" : "intake.status.review";
  return i.held ? "intake.status.pending.test" : "intake.status.pending";
}

/** Texto de cada motivo del nivel (los códigos los entrega el servidor). */
export const reasonKey = (code: string): string => `intake.reason.${code}`;

/** Si la persona debe ver el botón para enviar la ficha a revisión. */
export const mayEditFicha = (i: Pick<Intake, "can_edit">) => i.can_edit;
