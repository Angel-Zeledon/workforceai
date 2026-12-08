// Functions of direction (owner decision 2026-12-07): pure helpers of the assignment screen. The server decides who
// holds what; this only orders and edits the choice.

export const FUNCTIONS = ["business", "platform", "compliance", "finance"] as const;
export type DirectionFunction = (typeof FUNCTIONS)[number];

/** Adds or removes one function, keeping the order of FUNCTIONS and dropping anything unknown. */
export function toggleFunction(current: string[], f: string): string[] {
  const set = new Set(current);
  if (set.has(f)) set.delete(f);
  else set.add(f);
  return FUNCTIONS.filter((x) => set.has(x));
}

/** Reads the functions of a member from the server (anything odd is "none"). */
export function readFunctions(raw: unknown): string[] {
  return Array.isArray(raw) ? FUNCTIONS.filter((f) => raw.includes(f)) : [];
}

/** Where an administrator lands: Dirección de negocio (or the owner) in the direction view; any other function in Administración. */
export function adminLanding(level: string): "direction" | "administration" | "other" {
  return level === "direction" ? "direction" : level === "administration" ? "administration" : "other";
}
