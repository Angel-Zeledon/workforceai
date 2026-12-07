/** Pure helpers of «Dar de baja» / «Dados de baja» (backend/internal/api/agent_lifecycle.go). No React, no network. */

export type MemoryChoice = "archive" | "handover" | "delete";
export type TasksChoice = "cancel" | "reassign";

export interface RetireCandidate { id: string; name: string; title: string }
export interface RetirePreview {
  agent_id: string; name: string; office_id: string; office_name: string;
  open_tasks: number; candidates: RetireCandidate[]; position: string;
}
export interface RetireForm { memory: MemoryChoice; memoryTo: string; tasks: TasksChoice; tasksTo: string; note: string }
export interface RetiredAgent {
  id: string; name: string; role: string; title: string; office_id: string; office_name: string;
  retired_at: string; retired_by_name: string; note: string;
  memory: MemoryChoice; memory_to_name: string; memory_skipped: boolean;
  tasks: TasksChoice; tasks_cancelled: number; tasks_moved: number; can_rehire: boolean;
}

export const EMPTY_FORM: RetireForm = { memory: "archive", memoryTo: "", tasks: "cancel", tasksTo: "", note: "" };

/** The form is complete: a hand-over or a reassignment names who takes it, and that agent must be a candidate. */
export function retireReady(f: RetireForm, candidates: readonly RetireCandidate[]): boolean {
  const ok = (id: string) => candidates.some((c) => c.id === id);
  if (f.memory === "handover" && !ok(f.memoryTo)) return false;
  if (f.tasks === "reassign" && !ok(f.tasksTo)) return false;
  return true;
}

/** The body of POST /agents/{id}/retire. Whoever is not chosen is not sent. */
export function retireBody(f: RetireForm): { note: string; memory: { choice: MemoryChoice; to?: string }; tasks: { choice: TasksChoice; to?: string } } {
  return {
    note: f.note.trim(),
    memory: f.memory === "handover" ? { choice: f.memory, to: f.memoryTo } : { choice: f.memory },
    tasks: f.tasks === "reassign" ? { choice: f.tasks, to: f.tasksTo } : { choice: f.tasks },
  };
}

/** Newest retirement first, then by name: the order of the «Dados de baja» list. */
export function sortRetired(list: readonly RetiredAgent[]): RetiredAgent[] {
  return [...list].sort((a, b) => b.retired_at.localeCompare(a.retired_at) || a.name.localeCompare(b.name));
}
