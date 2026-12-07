// "Lo que recuerda tu agente" (the employee's view of what the agents keep about them): pure rules, no React.
// Contract: backend/internal/api/offices_person_memory.go (GET/PUT /memory/me, DELETE /memory/me/notes, PATCH /memory/notes/{id}).

export const MEMORY_MAX = 1000;

export interface PersonNote {
  id: string;
  text: string;
  created_at: string;
  edited_at?: string;
  /** The agent the person asked to remember it; "" / absent = the person wrote it in this screen. */
  agent_id?: string;
  agent_name?: string;
}

export interface SharedNote { id: string; text: string; created_at: string; author_name?: string }
export interface SharedMemory { scope: "office" | "company"; office_id?: string; office_name?: string; notes: SharedNote[] }

export interface PersonMemory {
  enabled: boolean;
  can_write: boolean;
  notes: PersonNote[];
  shared: SharedMemory[];
}

/** What is wrong with the text of a memory, or null. Same limit as the server. */
export function memoryIssue(text: string): "empty" | "long" | null {
  const t = text.trim();
  if (!t) return "empty";
  if ([...t].length > MEMORY_MAX) return "long";
  return null;
}

/** «Recuerda que prefiero…» typed in the box: the lead-in is not part of the memory. */
export function stripLeadIn(text: string): string {
  return text.trim().replace(/^(?:recuerda(?:\s+que)?|remember(?:\s+that)?|lembre-se(?:\s+de\s+que)?|lembra(?:\s+que)?)(?:[\s:,-]+|$)/i, "").trim();
}

/** Who saved it, for the line under a memory: the agent's name, or null when the person wrote it themself. */
export function savedBy(n: Pick<PersonNote, "agent_id" | "agent_name">): string | null {
  if (!n.agent_id) return null;
  return n.agent_name?.trim() || null;
}

/** The title of the shared block: the office's name, or the company. */
export function sharedTitle(s: Pick<SharedMemory, "scope" | "office_name">): string | null {
  return s.scope === "company" ? null : (s.office_name ?? "");
}

export function emptyMemory(): PersonMemory {
  return { enabled: true, can_write: true, notes: [], shared: [] };
}
