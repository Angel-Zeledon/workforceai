/** Reorganisations (P9): move an agent to another department and merge departments. Contract:
 *  backend/internal/api/reorg.go (POST /agents/{id}/move, POST /offices/{id}/merge, DELETE /org/departments/{id}?into=).
 *  The server decides who may and checks everything; this only builds the bodies and says which sentence a refusal gets. */

export interface Ref { id: string; name: string; position?: string }
export interface OfficeRef { id: string; name: string }

export interface MovePlan {
  applied: boolean; agent: Ref; from: OfficeRef; to: OfficeRef;
  freed_position?: Ref | null; new_position?: Ref | null;
  responsible_from: Ref; responsible_to: Ref;
  pending_tasks: number; cancelled: number;
}

export type PendingChoice = "cancel" | "finish";
export interface MoveForm { to: string; positionId: string; responsibleId: string; pending: PendingChoice }
export const EMPTY_MOVE: MoveForm = { to: "", positionId: "", responsibleId: "", pending: "finish" };

export function moveBody(f: MoveForm, dryRun: boolean) {
  return { to_office: f.to, position_id: f.positionId, responsible_id: f.responsibleId, pending: f.pending, dry_run: dryRun };
}

/** Can the move be applied: a destination, and when there is pending work the person chose to cancel it. */
export function moveReady(f: MoveForm, plan: MovePlan | null): boolean {
  if (!f.to || !plan) return false;
  return plan.pending_tasks === 0 || f.pending === "cancel";
}

export interface MergePlan {
  applied: boolean; from: OfficeRef; into: OfficeRef;
  agents: Ref[];
  positions: { name: string; new_name: string; occupants: number }[] | null;
  members: Ref[]; leaders: Ref[]; keep_leaders: string[];
  placements: number; notes: number; folder: string; folders: number; files: number;
  counts: Record<string, number>;
  budget: { from_usd: number; into_usd: number };
  house_rules: boolean;
}

export interface MergeForm { into: string; keepLeaders: string[] }
export const EMPTY_MERGE: MergeForm = { into: "", keepLeaders: [] };

export function mergeBody(f: MergeForm, dryRun: boolean) {
  return { into: f.into, keep_leaders: f.keepLeaders, dry_run: dryRun };
}

export function toggleLeader(list: readonly string[], id: string): string[] {
  return list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
}

/** Positions that will carry another name in the destination. */
export function renamedPositions(plan: MergePlan): { from: string; to: string }[] {
  return (plan.positions ?? []).filter((p) => p.name !== p.new_name).map((p) => ({ from: p.name, to: p.new_name }));
}

/** How many things hang from the department besides agents, people, positions and files (work, knowledge). */
export function workItems(plan: MergePlan): number {
  return Object.values(plan.counts ?? {}).reduce((a, b) => a + (Number.isFinite(b) ? b : 0), 0);
}

/** Is there anything at all to move: false = the department is empty and can simply be deleted. */
export function hasContent(plan: MergePlan): boolean {
  return plan.agents.length > 0 || (plan.positions ?? []).length > 0 || plan.members.length > 0 || plan.placements > 0 || plan.notes > 0
    || plan.files > 0 || plan.folders > 0 || workItems(plan) > 0 || plan.house_rules;
}

export type BudgetNote = "same" | "differs" | "noneFrom" | "noneInto";
/** What to say about the monthly limits: the destination's applies. */
export function budgetNote(b: MergePlan["budget"]): BudgetNote {
  if (b.from_usd === b.into_usd) return "same";
  if (b.from_usd <= 0) return "noneFrom";
  if (b.into_usd <= 0) return "noneInto";
  return "differs";
}

/** Places left in a position (null = unlimited). */
export function freePlaces(p: { capacity?: number | null; occupants: string[] }, agentId: string): number | null {
  const cap = p.capacity ?? 0;
  if (cap <= 0) return null;
  return Math.max(0, cap - p.occupants.filter((o) => o !== agentId).length);
}

/** Offices an agent can be moved to: every other one the person can enter. */
export function destinations<T extends { id: string; can_enter: boolean }>(offices: readonly T[], fromId: string): T[] {
  return offices.filter((o) => o.id !== fromId && o.can_enter);
}

/** The refusals of a reorganisation: their sentences are `reorg.err.<code>`. */
export const REORG_CODES = [
  "position_full", "pending_work", "only_direction", "personal_agent", "same_department", "private_department", "has_subdepartments",
  "too_many", "name_taken", "not_found", "humans_only", "destination_required", "no_positions",
] as const;

export function reorgErrorKey(err: unknown): string | null {
  const code = err && typeof err === "object" ? (err as { code?: unknown }).code : undefined;
  return typeof code === "string" && (REORG_CODES as readonly string[]).includes(code) ? `reorg.err.${code}` : null;
}

/** Deleting a department that still holds something answers destination_required: the screen then asks where it goes. */
export function needsDestination(err: unknown): boolean {
  return !!err && typeof err === "object" && (err as { code?: unknown }).code === "destination_required";
}
