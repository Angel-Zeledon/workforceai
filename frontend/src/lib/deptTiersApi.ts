import { call } from "./api";
import { MOCK } from "./config";

/** Contract: backend/internal/api/dept_authority.go (GET/PUT /offices/{id}/authority-tiers). The approvals by amount a
 *  department adds on top of the company's matrix: one row per approval level, each from an amount up. */

export const TIER_APPROVERS = ["dept_lead", "budget_owner", "parent_lead", "direction"] as const;
export type TierApprover = (typeof TIER_APPROVERS)[number];

export interface TierRow { approver: string; from: number }

export interface TiersView {
  rows: TierRow[];
  currency: string;
  lower_only: boolean;
  /** Rows of the company and of the departments above that already apply (shown as read-only context). */
  inherited: number;
  /** Rows that the screen cannot edit as a simple level (several bands, a position, a type of commitment). */
  other: number;
}

interface WireRow { commitment: string; currency: string; min: number; max: number; unlimited?: boolean; level: number; approver: { kind?: string; ref?: string }; dept?: string }

/** Turns the wire rows into the simple list: the rows of one level starting at an amount, in the order of the levels. */
export function readTiers(res: { rows?: WireRow[]; currency?: string; lower_only?: boolean; inherited?: unknown[] } | null | undefined): TiersView {
  const wire = [...(res?.rows ?? [])].sort((a, b) => a.level - b.level || a.min - b.min);
  const rows: TierRow[] = [];
  let other = 0;
  for (const r of wire) {
    if (r.commitment === "*" && r.unlimited && r.approver?.kind && !r.approver.ref && (TIER_APPROVERS as readonly string[]).includes(r.approver.kind)) rows.push({ approver: r.approver.kind, from: r.min });
    else other++;
  }
  return { rows, currency: res?.currency || "USD", lower_only: !!res?.lower_only, inherited: res?.inherited?.length ?? 0, other };
}

/** Builds the rows to save: level = position in the list; the first level covers every amount. */
export function writeTiers(rows: TierRow[], currency: string): WireRow[] {
  return rows.map((r, i) => ({ commitment: "*", currency, min: i === 0 ? 0 : Math.max(0, r.from), max: 0, unlimited: true, level: i + 1, approver: { kind: r.approver } }));
}

const enc = encodeURIComponent;
const path = (office: string) => `/offices/${enc(office)}/authority-tiers`;

export const deptTiersApi = {
  get: async (office: string): Promise<TiersView> => (MOCK ? { rows: [{ approver: "budget_owner", from: 0 }, { approver: "dept_lead", from: 5000 }], currency: "USD", lower_only: false, inherited: 0, other: 0 } : readTiers(await call("GET", path(office)))),
  put: (office: string, rows: TierRow[], currency: string): Promise<unknown> => (MOCK ? Promise.resolve({}) : call("PUT", path(office), { rows: writeTiers(rows, currency) })),
};
