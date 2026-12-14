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
  /** "department/<id>" | "agent/<id>" -> thresholds (a cap without an entry keeps the default notice). */
  alerts?: Record<string, number[]>;
  default_alerts?: number[];
  can_edit_period: boolean;
  can_edit_all: boolean;
  /** The offices the viewer leads: there they may only make a cap stricter. */
  managed_offices: string[] | null;
}

/** The alert thresholds of a cap: the percentages at which the people who answer for it are told (once each per period). */
export const DEFAULT_ALERTS = [80, 100];
export const MAX_ALERTS = 8;
export const MAX_ALERT_PCT = 300;

/** "50, 80, 100" -> [50, 80, 100] sorted without duplicates; "" -> [] (back to the default); anything invalid -> null. */
export function parseAlerts(raw: string): number[] | null {
  const parts = raw.split(/[\s,;]+/).map((x) => x.replace("%", "")).filter(Boolean);
  const out: number[] = [];
  for (const p of parts) {
    if (!/^\d{1,3}$/.test(p)) return null;
    const n = Number(p);
    if (n < 1 || n > MAX_ALERT_PCT) return null;
    if (!out.includes(n)) out.push(n);
  }
  if (out.length > MAX_ALERTS) return null;
  return out.sort((a, b) => a - b);
}
export const alertsText = (l: number[] | undefined | null) => (l ?? []).join(", ");

export const CAP_MODES: CapMode[] = ["warn", "approve", "stop"];
export const DEFAULT_CAPS: CapsInfo = { period: { kind: "monthly", start_month: 1 }, modes: {}, default_mode: "approve", can_edit_period: false, can_edit_all: false, managed_offices: [] };

export const modeLabelKey = (m: CapMode) => `capmode.mode.${m}`;
export const modeHintKey = (m: CapMode) => `capmode.hint.${m}`;

export const modeOf = (caps: CapsInfo, scope: CapScope, id: string): CapMode => caps.modes[`${scope}/${id}`] ?? caps.default_mode ?? "approve";

export const alertsOf = (caps: CapsInfo, scope: CapScope, id: string): number[] => caps.alerts?.[`${scope}/${id}`] ?? [];

/** Who may change the thresholds of a cap: the direction, and the leader of the department it belongs to. */
export const canEditAlerts = (caps: CapsInfo, officeId: string) => caps.can_edit_all || (!!officeId && (caps.managed_offices ?? []).includes(officeId));

const strictness =(m: CapMode) => (m === "warn" ? 0 : m === "stop" ? 2 : 1);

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
