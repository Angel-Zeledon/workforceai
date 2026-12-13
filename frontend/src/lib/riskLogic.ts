// Risk classes of an action (the server decides: backend/internal/connections/riskclass.go). This only names them for
// the person reading a card or a connection, in plain words.

export const RISK_CLASSES = ["READ", "DRAFT", "WRITE", "DESTRUCTIVE"] as const;
export type RiskClassName = (typeof RISK_CLASSES)[number];

/** Reads what the server sent; anything unknown is WRITE (the careful reading), never READ. */
export function readClass(raw: unknown): RiskClassName {
  return typeof raw === "string" && (RISK_CLASSES as readonly string[]).includes(raw) ? (raw as RiskClassName) : "WRITE";
}

/** Texts of a class (i18n keys). */
export const classLabelKey = (c: RiskClassName) => `risk.class.${c}` as const;
export const classHelpKey = (c: RiskClassName) => `risk.help.${c}` as const;

/** Colour of the badge: green reads, blue drafts, amber writes, red destroys (the same scale as the risk chips). */
const TONE: Record<RiskClassName, string> = { READ: "#2f7d55", DRAFT: "#0A66C2", WRITE: "#a86208", DESTRUCTIVE: "#b4443c" };
export const classTone = (c: RiskClassName) => TONE[c];

/** Whether a person always approves it: DESTRUCTIVE never has an exception; WRITE only an allowance of compliance. */
export function alwaysAsksAPerson(c: RiskClassName): boolean {
  return c === "DESTRUCTIVE";
}

/** Only WRITE capabilities can be allowed by compliance (the server refuses the rest when saved). */
export function canBeAllowed(c: RiskClassName): boolean {
  return c === "WRITE";
}

export interface CapabilityClass { capability: string; provider: string; name: string; class: string; label_key: string; per_tool?: boolean; can_allow: boolean }

/** The WRITE capabilities, in the order the server sent them (the ones an allowance can be set for). */
export function allowableCapabilities(all: CapabilityClass[]): CapabilityClass[] {
  return all.filter((c) => readClass(c.class) === "WRITE" && c.can_allow);
}

export interface Allowance { dept_id: string; capability: string; allow: boolean; reason: string; set_by: string; set_at: string }

/** What a department shows: the decision set on it or, failing that, the nearest one above (`chain` = the department, then the
 * departments above it, nearest first; "" is the whole company). A refusal anywhere on the way wins over an allowance. */
export function effectiveAllowance(list: Allowance[], capability: string, chain: string[]): { allowed: boolean; source: string; reason: string } | null {
  const of = (id: string) => list.find((a) => a.capability === capability && a.dept_id === id);
  const keys = [...chain, ""];
  for (const k of keys) { const a = of(k); if (a && !a.allow) return { allowed: false, source: a.dept_id, reason: a.reason }; }
  for (const k of keys) { const a = of(k); if (a && a.allow) return { allowed: true, source: a.dept_id, reason: a.reason }; }
  return null;
}
