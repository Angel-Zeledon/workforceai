/** Open positions ("lugares libres") and the deletion of a position with holders. No imports: node --test runs it.
 *
 *  A position may carry a `capacity` (how many agents it holds) and a suggested specialty; both are optional and
 *  arrive from the server when they exist. Without a capacity the position is unlimited and always has room. */

export interface SeatPosition {
  id: string;
  name: string;
  occupants: string[];
  /** places of the position; missing, null or 0 = unlimited */
  capacity?: number | null;
  /** specialty (role template id) the position suggests; either field name is read */
  suggested_template?: string | null;
  suggested_specialty?: string | null;
}

/** Free places of a position, or null when it has no capacity (unlimited). */
export function freePlaces(p: Pick<SeatPosition, "occupants" | "capacity">): number | null {
  const cap = typeof p.capacity === "number" && p.capacity > 0 ? p.capacity : null;
  if (cap === null) return null;
  return Math.max(0, cap - (p.occupants?.length ?? 0));
}

/** Whether somebody can still be hired into it. */
export const hasFreePlace = (p: Pick<SeatPosition, "occupants" | "capacity">): boolean => {
  const n = freePlaces(p);
  return n === null || n > 0;
};

/** The specialty a position suggests ("" when it suggests none). */
export const suggestedSpecialty = (p: Pick<SeatPosition, "suggested_template" | "suggested_specialty"> | undefined | null): string =>
  (p?.suggested_template || p?.suggested_specialty || "").trim();

/** Positions where a hire may go. */
export const openPositions = <P extends SeatPosition>(ps: P[]): P[] => ps.filter(hasFreePlace);

/** Whether the person may hire in this department: the direction always; a leader only when it was delegated. The
 *  server decides anyway: this only avoids offering what it refuses. */
export function mayHireHere(o: { can_enter: boolean; can_manage: boolean; general: boolean }, admin: boolean, delegatedHire: boolean): boolean {
  if (!o.can_enter) return false;
  if (admin) return true;
  return o.can_manage && !o.general && delegatedHire;
}

/** Where the holders of a position can go when it is deleted: the other positions of the department. */
export const moveChoices = <P extends { id: string }>(ps: P[], id: string): P[] => ps.filter((p) => p.id !== id);

/** Whether deleting needs a destination first. */
export const deleteNeedsDestination = (p: Pick<SeatPosition, "occupants">): boolean => (p.occupants?.length ?? 0) > 0;

export interface DeleteImpact {
  occupants: string[];
  move_to: string;
  move_to_name: string;
  skills_removed: string[];
  folders: { path: string; from: string; to: string }[];
  reparented: string[];
}

/** Whether the holders lose something with the move. */
export const losesSomething = (i: Pick<DeleteImpact, "skills_removed" | "folders">): boolean => i.skills_removed.length > 0 || i.folders.length > 0;

/** Destination values: "" = not chosen yet, "none" = «sin puesto», otherwise a position id. */
export const MOVE_NONE = "none";
export const destinationChosen = (v: string): boolean => v !== "";
