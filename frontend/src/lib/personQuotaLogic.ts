/**
 * Monthly quota per person (docs/competitive-review-2026-12-corporativo.md, point 6). Pure rules of the screens: no React,
 * no network. Contract: backend/internal/api/person_quota.go. The server decides everything; this only presents it.
 */

export type QuotaState = "none" | "ok" | "near" | "over";

export interface QuotaStatus {
  limit_usd: number;
  base_usd: number;
  extra_usd: number;
  spent_usd: number;
  used_pct: number;
  state: QuotaState;
  /** The person has an exception (their quota is not the default one). */
  custom: boolean;
  /** Where the limit comes from: "account" (its exception), the id of a department, or "company". */
  from?: string;
}

export interface QuotaMine extends QuotaStatus {
  asked: boolean;
  request_id?: string;
}

export interface QuotaPerson extends QuotaStatus {
  user_id: string;
  name: string;
  office_id?: string;
  office_name?: string;
  editable: boolean;
}

/** The monthly limit of each account of a department. */
export interface QuotaDept {
  office_id: string;
  name: string;
  /** null = none of its own: its accounts follow the department above, or the company. */
  own_usd: number | null;
  effective_usd: number;
  from: string;
  /** Its leader asked for more and nobody answered yet. */
  asked: boolean;
}

export interface QuotaConfig { default_usd: number; /** Percentages of the quota at which the person is told; absent = 80 and 100. */ alert_pcts?: number[] }

export interface QuotaPeople {
  month_start: string;
  config: QuotaConfig;
  can_edit_config: boolean;
  people: QuotaPerson[];
  departments: QuotaDept[];
}

/** What the person sees in their chat: nothing until the quota is close (80%) or used up. */
export function noticeOf(s: Pick<QuotaStatus, "state"> | null | undefined): "near" | "over" | null {
  return s?.state === "near" || s?.state === "over" ? s.state : null;
}

/** Width (0-100) of a usage bar. */
export function quotaBar(pct: number): number {
  return Number.isFinite(pct) ? Math.max(0, Math.min(100, pct)) : 0;
}

export type QuotaTone = "mute" | "ok" | "warn" | "err";
export function toneOf(state: QuotaState): QuotaTone {
  return state === "over" ? "err" : state === "near" ? "warn" : state === "ok" ? "ok" : "mute";
}

/** An amount typed in USD: "" -> {ok:true, value:null} when `emptyIsDefault`, else 0; negative, not a number or absurdly
 * large is refused. */
export function parseAmount(raw: string, emptyIsDefault = false): { ok: true; value: number | null } | { ok: false } {
  const s = raw.trim().replace(",", ".");
  if (s === "") return { ok: true, value: emptyIsDefault ? null : 0 };
  const n = Number(s);
  if (!Number.isFinite(n) || n < 0 || n > 1_000_000) return { ok: false };
  return { ok: true, value: Math.round(n * 100) / 100 };
}

/** The text of a person's field: their own exception, or empty when they follow the default. */
export const fieldOf = (p: Pick<QuotaPerson, "custom" | "base_usd">): string => (p.custom ? String(p.base_usd) : "");

/** Whether the typed value differs from what is saved. */
export function isDirty(p: Pick<QuotaPerson, "custom" | "base_usd">, raw: string): boolean {
  const v = parseAmount(raw, true);
  if (!v.ok) return false;
  return p.custom ? v.value !== p.base_usd : v.value !== null;
}

/** A department's limit in the shape of fieldOf / isDirty. */
export const deptField = (d: Pick<QuotaDept, "own_usd">): Pick<QuotaPerson, "custom" | "base_usd"> => ({ custom: d.own_usd !== null, base_usd: d.own_usd ?? 0 });

/** Whose limit the accounts of a department follow ("" when that department is not one the viewer sees). */
export function originOf(d: Pick<QuotaDept, "office_id" | "from">, all: readonly Pick<QuotaDept, "office_id" | "name">[]): { kind: "own" | "company" } | { kind: "above"; name: string } {
  if (d.from === "company") return { kind: "company" };
  if (d.from === d.office_id) return { kind: "own" };
  return { kind: "above", name: all.find((x) => x.office_id === d.from)?.name ?? "" };
}

/** The money in plain text ("$8.40"). */
export const money = (n: number) => `$${(Math.round(n * 100) / 100).toFixed(2)}`;
