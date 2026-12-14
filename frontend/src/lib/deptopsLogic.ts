/** Pure helpers of the Finanzas, Compras, RR. HH. and Legal screens. Every text is an i18n key (dops.*). */

/** Amounts of purchases come in cents. */
export const fromCents = (c: number): number => Math.round(c) / 100;
export const toCents = (v: number): number => Math.round(v * 100);

export function money(v: number, currency = ""): string {
  const s = new Intl.NumberFormat("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v);
  return currency ? `${s} ${currency}` : s;
}

/** The i18n key of the sentence of a refusal code, or "" when the screen has none (then the generic error note speaks). */
export function errCodeKey(code: string | undefined, has: (k: string) => boolean): string {
  if (!code) return "";
  const k = `dops.err.${code}`;
  return has(k) ? k : "";
}

const TASK_NEXT: Record<string, string[]> = {
  pending: ["in_progress", "exception"], in_progress: ["in_review", "done", "exception"], in_review: ["in_progress"], done: [], exception: ["in_progress"],
};
/** The states a task of the close may move to from its current one (the server enforces the same graph and who may do it). */
export function nextTaskStates(s: string, needReview: boolean): string[] {
  const n = TASK_NEXT[s] ?? [];
  return needReview ? n.filter((x) => x !== "done") : n;
}

const TASK_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "mute"> = { done: "ok", in_review: "info", in_progress: "info", pending: "mute", exception: "warn" };
export const taskTone = (s: string, overdue?: boolean) => (overdue && s !== "done" ? "bad" : TASK_TONE[s] ?? "mute");

export function docTone(status?: string): "ok" | "warn" | "bad" | "mute" {
  return status === "valid" ? "ok" : status === "expiring" ? "warn" : status === "expired" ? "bad" : "mute";
}

/** Framework use: the bar turns amber at 80 % and red from 100 %. */
export function usageTone(pct: number): "ok" | "warn" | "bad" { return pct >= 100 ? "bad" : pct >= 80 ? "warn" : "ok"; }

/** Reasons of an order that block it first, then the warnings. */
export function sortReasons<T extends { severity: string }>(l: T[]): T[] {
  return [...l].sort((a, b) => Number(b.severity === "block") - Number(a.severity === "block"));
}

/** The weights of a quotation table must add up to 100. */
export function weightsOk(weights: number[]): boolean { return Math.abs(weights.reduce((a, b) => a + b, 0) - 100) < 0.01; }

export function bandTone(status?: string): "ok" | "warn" | "mute" { return status === "within" ? "ok" : status === "below" || status === "above" ? "warn" : "mute"; }

/** A NOM-035 group below the floor cannot be stored (the server refuses it as well). */
export const NOM_MIN_GROUP = 5;
export const NOM_CATEGORIES = ["environment", "activity", "time", "leadership"] as const;
export const NOM_LEVELS = ["nulo", "bajo", "medio", "alto", "muy_alto"] as const;
export function nomCountsOk(respondents: number, counts: Record<string, number>): boolean {
  return Object.values(counts).reduce((a, b) => a + b, 0) === respondents;
}

/** Operations of a PLD notice by how pressing it is: missed, due soon, open, filed. */
export function noticeTone(status: string, daysLeft?: number): "ok" | "warn" | "bad" | "mute" {
  if (status === "filed") return "ok";
  if (status === "missed") return "bad";
  return daysLeft !== undefined && daysLeft <= 3 ? "warn" : "mute";
}

export function repseTone(status: string): "ok" | "warn" | "bad" | "mute" {
  return status === "valid" ? "ok" : status === "expiring" || status === "unverified" ? "warn" : status === "expired" || status === "unregistered" ? "bad" : "mute";
}
