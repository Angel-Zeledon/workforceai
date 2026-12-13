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

/** The parts of the menus that depend on a function of direction (the server answers 403 or an empty list otherwise). */
export type FunctionArea = "direction" | "billing" | "audit" | "legal" | "platform" | "controls";

/** Which functions open each area; it mirrors backend/internal/auth/functions.go and governance_wire.go. */
const AREA_FUNCTIONS: Record<FunctionArea, readonly DirectionFunction[]> = {
  direction: ["business"], // the direction panel and the adoption of every department
  billing: ["finance", "business"], // plan, contract and billing
  audit: ["compliance", "business"], // the audit log
  legal: ["compliance", "business"], // legal holds
  platform: ["platform"], // people, API tokens and webhooks
  controls: ["finance", "compliance", "business"], // collections, client onboarding and hiring pay rules
};

/**
 * Whether a menu entry of an area is shown. `held` is what GET /me/functions answered; null while it is not known (or
 * in the open demo): everything is shown then. The owner holds every function, so nothing is hidden from them. This
 * only presents: every route checks again on the server.
 */
export function showArea(held: string[] | null, area: FunctionArea): boolean {
  if (held === null) return true;
  return AREA_FUNCTIONS[area].some((f) => held.includes(f));
}
