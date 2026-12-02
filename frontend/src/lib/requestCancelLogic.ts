// Pure logic of "Cancelar pedido" (no React, no path aliases: unit-testable with node --test). A normal request that is
// running or waiting can be cancelled by a person; the confirmation says what will stop.

/** Request states from which it can be cancelled: it is still planning, running, paused or waiting for a person. */
const CANCELLABLE = new Set(["planning", "running", "awaiting_approval", "awaiting_confirmation", "paused"]);
export const canCancelRequest = (status: string | undefined): boolean => !!status && CANCELLABLE.has(status);

/** Tasks that still have work ahead (the ones a cancellation stops or cancels). */
const OPEN_TASK = new Set(["pending", "running", "awaiting_approval", "needs_input"]);

export interface CancelCounts { tasks: number; approvals: number }

/** What the cancellation of a request will stop: its open tasks and the pending approvals of its tasks. */
export function cancelCounts(
  requestId: string,
  tasks: { id: string; request_id: string; status: string }[],
  approvals: { task_id: string; status: string }[],
): CancelCounts {
  const mine = tasks.filter((t) => t.request_id === requestId);
  const ids = new Set(mine.map((t) => t.id));
  return {
    tasks: mine.filter((t) => OPEN_TASK.has(t.status)).length,
    approvals: approvals.filter((a) => a.status === "pending" && ids.has(a.task_id)).length,
  };
}

/** The words of the confirmation, from translated pieces: "Se detendrán 3 tareas y se cancelará 1 aprobación; nada pendiente saldrá." */
export function cancelSentence(c: CancelCounts, w: { tasks: (n: number) => string; approvals: (n: number) => string; and: string; confirm: (parts: string) => string; nothing: string }): string {
  const parts: string[] = [];
  if (c.tasks > 0) parts.push(w.tasks(c.tasks));
  if (c.approvals > 0) parts.push(w.approvals(c.approvals));
  return parts.length ? w.confirm(parts.join(w.and)) : w.confirm(w.nothing);
}
