/** Pure logic of «Jurídico y RR. HH.» (tests: hrLegalLogic.test.mjs). The server decides who may see and do what
 * (backend/internal/hrlegal); this file only names, orders and warns. */

export interface Contract {
  id: string; dept_id: string; title: string; parties: string[]; start: string; end: string; term_months: number; notice_days: number;
  auto_renew: boolean; amount: number; currency: string; owner: string; source: string; citations: Record<string, string>;
  confirmed: boolean; status: string; notice_deadline: string; days_to_notice?: number; no_owner: boolean; urgent: boolean;
}
export interface Extracted {
  parties: string[]; start: string; end: string; term_months: number; notice_days: number; auto_renew: boolean; amount: number; currency: string;
  citations: Record<string, string>; missing: string[];
}
export interface Finding { code: string; severity: "alert" | "warning" | "info"; employee: string; message: string; needs_other?: boolean; resolved: boolean }
export interface PayReview { id: string; period: string; employees: number; compared_with: string; findings: Finding[]; notes: string[] }
export interface PackStatus {
  agent_id: string; agent_name: string; affects_employment: boolean; version: number; delivered: boolean; stale: boolean; blocks: boolean;
}
export interface CaseRow { id: string; type: string; title: string; status: string; legal_hold: boolean; owner: string }
export interface Envelope { id: string; title: string; status: string; provider: string; doc_type: string; signed_path?: string; error?: string }

export const CASE_TYPES: Record<string, string> = { investigation: "Investigación", litigation: "Litigio" };
export const ENVELOPE_STATUS: Record<string, string> = {
  draft: "Preparada, falta la aprobación de otra persona", sent: "Enviada al proveedor de firma", signed: "Firmada y archivada",
  declined: "Rechazada por un firmante", expired: "Caducada", failed: "El proveedor no la aceptó",
};
export const FINDING_TITLE: Record<string, string> = {
  duplicate_employee: "Empleado repetido", shared_account: "Cuenta compartida", bad_account: "Cuenta con formato inválido", no_account: "Sin cuenta bancaria",
  no_deductions: "Sin deducciones", net_mismatch: "El neto no cuadra", below_minimum: "Bajo el mínimo cargado", salary_change_no_record: "Cambio de salario sin registro",
  salary_jump: "Cambio grande de salario", bank_change: "Cambio de cuenta bancaria", new_employee: "Empleado nuevo", missing_employee: "Ya no aparece",
};
export const RIGHT_KINDS: Record<string, string> = {
  access: "Acceso", rectification: "Rectificación", erasure: "Cancelación o supresión", objection: "Oposición", portability: "Portabilidad", restriction: "Limitación",
};

const SEV_RANK = { alert: 0, warning: 1, info: 2 } as const;

/** Exceptions most serious first, the ones already checked last. */
export function orderFindings(fs: Finding[]): Finding[] {
  return [...fs].map((f, i) => ({ f, i })).sort((a, b) => Number(a.f.resolved) - Number(b.f.resolved) || SEV_RANK[a.f.severity] - SEV_RANK[b.f.severity] || a.i - b.i).map((x) => x.f);
}

export function findingSummary(r: PayReview): string {
  const open = r.findings.filter((f) => !f.resolved);
  const alerts = open.filter((f) => f.severity === "alert").length;
  if (open.length === 0) return "Sin excepciones abiertas.";
  return `${open.length} excepciones abiertas, ${alerts} por revisar primero.`;
}

/** «faltan 12 días», «vence hoy», «ya pasó hace 3 días»: the notice deadline in words. */
export function noticeText(days: number | undefined): string {
  if (days === undefined) return "Sin fecha límite";
  if (days === 0) return "La fecha límite de aviso es hoy";
  if (days > 0) return `Faltan ${days} ${days === 1 ? "día" : "días"} para avisar`;
  const n = -days;
  return `La fecha límite pasó hace ${n} ${n === 1 ? "día" : "días"}`;
}

export type Tone = "ok" | "warn" | "bad" | "mute";
export function contractTone(c: Pick<Contract, "confirmed" | "days_to_notice" | "status">): Tone {
  if (c.status === "renewed" || c.status === "ended") return "mute";
  if (!c.confirmed) return "warn";
  if (c.days_to_notice === undefined) return "mute";
  if (c.days_to_notice < 0) return "bad";
  return c.days_to_notice <= 30 ? "warn" : "ok";
}

/** What the person still has to fill in after the extraction (nothing is guessed). */
export const MISSING_LABEL: Record<string, string> = {
  parties: "las partes", start: "la fecha de inicio", end: "la fecha de vencimiento", notice: "el preaviso", auto_renew: "si se renueva sola",
};
export function missingText(x: Pick<Extracted, "missing">): string {
  const l = x.missing.map((m) => MISSING_LABEL[m] ?? m);
  return l.length ? `No encontré: ${l.join(", ")}. Complétalo a mano.` : "";
}

/** A pack that has to be delivered before an agent that affects employment goes live. */
export function packBadge(p: PackStatus): { text: string; tone: Tone } {
  if (!p.affects_employment) return { text: "No toca decisiones laborales", tone: "mute" };
  if (p.delivered && p.stale) return { text: "Cambió después de la entrega: entrégalo de nuevo", tone: "warn" };
  if (p.delivered) return { text: "Entregado", tone: "ok" };
  return { text: p.blocks ? "Falta entregarlo: el agente sigue en prueba" : "Falta entregarlo", tone: "bad" };
}

export function envelopeText(e: Pick<Envelope, "status">): string {
  return ENVELOPE_STATUS[e.status] ?? e.status;
}

/** The sentence shown for an error code of these screens (404 hides what the person may not know exists). */
export function hrErrorText(status: number): string {
  if (status === 403) return "Esto lo ven y lo cambian otras personas de la empresa.";
  if (status === 404) return "No existe o no tienes acceso.";
  return "";
}
