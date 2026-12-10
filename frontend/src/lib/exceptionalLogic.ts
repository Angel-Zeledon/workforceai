// Exceptional access to a private department: pure helpers (the server decides who may ask, approve or read).

export interface ExceptionalCase {
  id: string; office_id: string; office_name: string; requested_by: string; reason: string; hours: number;
  status: string; state: "pending" | "active" | "expired" | "denied" | "revoked";
  requested_at: string; decided_by?: string; decided_at?: string; decision_note?: string; expires_at?: string;
  /** standard: the leader of the department decides; investigation: two people of Cumplimiento. Always read-only. */
  kind?: "standard" | "investigation"; mode?: "read"; confidential?: boolean; legal_basis?: string;
  approvals?: { by: string; role: string; at: string; note?: string }[];
}

export const MIN_BASIS = 10;

/** Who decides a request, as the person asking should be told (i18n key). */
export const deciderKey = (c: Pick<ExceptionalCase, "kind">): string => (c.kind === "investigation" ? "func.xa.decider.compliance" : "func.xa.decider.leader");

/** An investigation needs two approvals; a standard request, the leader's. */
export const approvalsNeeded = (c: Pick<ExceptionalCase, "kind">): number => (c.kind === "investigation" ? 2 : 1);

/** The request can be sent with this kind: a confidential investigation also needs its legal basis. */
export function canSendKind(kind: string, confidential: boolean, basis: string): boolean {
  if (confidential) return kind === "investigation" && basis.trim().length >= MIN_BASIS;
  return kind === "standard" || kind === "investigation";
}

export const DEFAULT_HOURS = 72;
export const MAX_HOURS = 168;
export const MIN_REASON = 10;

/** Hours the person typed, or null when it is not a whole number between 1 and the maximum. */
export function parseHours(v: string): number | null {
  const n = Number(v.trim());
  return Number.isInteger(n) && n >= 1 && n <= MAX_HOURS ? n : null;
}

/** The request can be sent: a department, a real reason and a valid duration. */
export function canSendRequest(office: string, reason: string, hours: string): boolean {
  return office !== "" && reason.trim().length >= MIN_REASON && parseHours(hours) !== null;
}

/** A case still needs the person's attention (pending, or active and theirs to close). */
export function isOpen(c: Pick<ExceptionalCase, "state">): boolean { return c.state === "pending" || c.state === "active"; }

/** The i18n key of the state of a case. */
export const stateKey = (state: string): string => `func.xa.state.${["pending", "active", "expired", "denied", "revoked"].includes(state) ? state : "expired"}`;
