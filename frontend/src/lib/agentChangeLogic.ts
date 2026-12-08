// "Pedir un cambio a mi agente": pure rules, no React. Contract: backend/internal/api/agent_change.go
// (POST /agent-changes, GET /agent-changes/mine, PUT /agent-changes/mine/seen, POST /agent-changes/{id}/done|decline).

export const CHANGE_MAX = 1000;
export const NOTE_MAX = 500;

export type ChangeStatus = "pending" | "done" | "declined";

export interface ChangeRequest {
  id: string;
  agent_id: string;
  agent_name: string;
  text: string;
  status: ChangeStatus;
  /** What the person who answered tells the employee. */
  note?: string;
  answered_by?: string;
  seen: boolean;
  created_at: string;
  resolved_at?: string;
}

export interface MyChanges { requests: ChangeRequest[]; unseen: number }

/** What is wrong with the text of a request, or null. Same limit as the server (characters, not bytes). */
export function changeIssue(text: string): "empty" | "long" | null {
  const t = text.trim();
  if (!t) return "empty";
  if ([...t].length > CHANGE_MAX) return "long";
  return null;
}

/** What is wrong with the answer of a request: declining needs the reason; a note is never longer than the server allows. */
export function answerIssue(done: boolean, note: string): "reason" | "long" | null {
  const n = note.trim();
  if ([...n].length > NOTE_MAX) return "long";
  if (!done && !n) return "reason";
  return null;
}

/** The i18n key of a status, in the employee's words. */
export const statusKey = (s: string) => (s === "done" ? "empchg.status.done" : s === "declined" ? "empchg.status.declined" : "empchg.status.pending");

/** Answers the employee has not read yet (the dot on the button). */
export const unseenOf = (rs: Pick<ChangeRequest, "status" | "seen">[]) => rs.filter((r) => r.status !== "pending" && !r.seen).length;

/** The requests of one agent first (the one on screen), then the others; each group keeps the server's order (newest first). */
export function forAgent(rs: ChangeRequest[], agentId: string): ChangeRequest[] {
  return [...rs.filter((r) => r.agent_id === agentId), ...rs.filter((r) => r.agent_id !== agentId)];
}
