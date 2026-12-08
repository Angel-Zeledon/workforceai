/**
 * Mode and period of the spending caps (owner decision 2026-12-07: at 100 % the service is not cut by default).
 * Contract: backend/internal/api/budget_caps.go. The server decides who may change what; this file only presents it.
 */

export type CapMode = "warn" | "approve" | "stop";
export type CapScope = "department" | "agent";
export type PeriodKind = "monthly" | "fiscal_year";

export interface BudgetPeriod { kind: PeriodKind; start_month: number; start?: string; end?: string }

export interface CapsInfo {
  period: BudgetPeriod;
  /** "department/<id>" | "agent/<id>" -> mode. A cap without an entry has the default mode. */
  modes: Record<string, CapMode>;
  default_mode: CapMode;
  can_edit_period: boolean;
  can_edit_all: boolean;
  /** The offices the viewer leads: there they may only make a cap stricter. */
  managed_offices: string[] | null;
}

export const CAP_MODES: CapMode[] = ["warn", "approve", "stop"];
export const DEFAULT_CAPS: CapsInfo = { period: { kind: "monthly", start_month: 1 }, modes: {}, default_mode: "approve", can_edit_period: false, can_edit_all: false, managed_offices: [] };

export const modeLabelKey = (m: CapMode) => `capmode.mode.${m}`;
export const modeHintKey = (m: CapMode) => `capmode.hint.${m}`;

export const modeOf = (caps: CapsInfo, scope: CapScope, id: string): CapMode => caps.modes[`${scope}/${id}`] ?? caps.default_mode ?? "approve";

const strictness = (m: CapMode) => (m === "warn" ? 0 : m === "stop" ? 2 : 1);

/** The modes the viewer may pick for a cap: the direction any; a leader of that department only the current one or a stricter one. */
export function allowedModes(caps: CapsInfo, scope: CapScope, id: string, officeId: string): CapMode[] {
  const cur = modeOf(caps, scope, id);
  if (caps.can_edit_all) return CAP_MODES;
  if (officeId && (caps.managed_offices ?? []).includes(officeId)) return CAP_MODES.filter((m) => strictness(m) >= strictness(cur));
  return [];
}

export const MONTH_KEYS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"] as const;

/** Key and values of the sentence that names the period ("Mensual" / "Año fiscal desde abril"). */
export function periodSentence(p: BudgetPeriod): { key: string; month?: string } {
  if (p.kind === "fiscal_year") return { key: "capmode.period.fiscal", month: MONTH_KEYS[Math.min(11, Math.max(0, (p.start_month || 1) - 1))] };
  return { key: "capmode.period.monthly" };
}

/** The label a column of a table uses for the amount of the period. */
export const periodWord = (p: BudgetPeriod) => (p.kind === "fiscal_year" ? "capmode.word.year" : "capmode.word.month");

export function validPeriod(kind: PeriodKind, startMonth: number): boolean {
  return kind === "monthly" || (Number.isInteger(startMonth) && startMonth >= 1 && startMonth <= 12);
}

/** The extra a person may approve: a positive number. */
export function parseExtra(raw: string): number | null {
  const n = Number(String(raw).replace(",", ".").trim());
  return Number.isFinite(n) && n > 0 && n <= 1e9 ? n : null;
}
