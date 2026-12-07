/**
 * Pure helpers of "Catálogo de agentes de la empresa" (backend/internal/agentcatalog, backend/internal/api/agent_catalog.go).
 * A leader proposes one agent of their department, the direction approves it (never the same person), and it only gets in
 * when the agent's latest employee test passed. No React, no network.
 */

export type CatStatus = "pending" | "published" | "in_review" | "rejected" | "withdrawn";

export interface CatUse { office_id: string; office_name: string; agent_id: string; at: string }
export interface CatOwner { user_id: string; name: string }
export interface CatItem {
  id: string; source_agent_id: string; source_role: string; name: string; title: string; summary: string;
  office_id: string; office_name: string; owners: CatOwner[]; status: CatStatus; review_reasons: string[];
  test_score: number; test_passed: number; test_total: number; test_at: string;
  proposed_by: string; proposed_by_name: string; proposed_at: string; decided_by_name: string; decided_at: string; note: string;
  used_by: CatUse[]; can_review: boolean; can_withdraw: boolean; can_resubmit: boolean; can_use: boolean;
}
export interface CatOffice { id: string; name: string }
export interface CatAgent { agent_id: string; name: string; title: string; office_id: string; office_name: string; listed: boolean }
export interface CatalogData { items: CatItem[]; can_review: boolean; offices: CatOffice[]; proposable: CatAgent[]; min_cases: number }

export const CATALOG_SUMMARY_MAX = 600;

/** The three groups the screen shows, in this order: what can be used, what waits for the direction, what is closed. */
export function groupItems(items: readonly CatItem[]): { published: CatItem[]; pending: CatItem[]; closed: CatItem[] } {
  return {
    published: items.filter((i) => i.status === "published" || i.status === "in_review"),
    pending: items.filter((i) => i.status === "pending"),
    closed: items.filter((i) => i.status === "rejected" || i.status === "withdrawn"),
  };
}

export const statusKey = (s: CatStatus): string => `catalog.status.${s}`;

const KNOWN_REASONS = new Set(["config_changed", "test_failed", "test_missing", "test_incomplete", "test_too_few", "agent_gone"]);
/** The sentence keys that say why an entry is in review (an unknown reason is left out: never a raw code on screen). */
export function reasonKeys(reasons: readonly string[] | undefined): string[] {
  return (reasons ?? []).filter((r) => KNOWN_REASONS.has(r)).map((r) => `catalog.reason.${r}`);
}

export type Tone = "good" | "mixed" | "bad" | "plain";
export function statusTone(s: CatStatus): Tone {
  return s === "published" ? "good" : s === "pending" || s === "in_review" ? "mixed" : s === "rejected" ? "bad" : "plain";
}

/** The test line of a card: passed over graded, as "3 de 3". */
export const testRatio = (i: Pick<CatItem, "test_passed" | "test_total">): string => `${i.test_passed}/${i.test_total}`;

/** The agents someone could still propose (not already pending or published). */
export const proposableAgents = (d: Pick<CatalogData, "proposable">): CatAgent[] => d.proposable.filter((a) => !a.listed);

const KNOWN_CODES = new Set(["test_missing", "test_incomplete", "test_failed", "test_too_few", "self_approval", "already_listed", "not_pending", "not_usable", "agent_gone"]);
/** The message key of a failed action: by the backend's code, then by the status; never the text of the error. */
export function catalogErrKey(err: unknown): string {
  const e = err as { status?: number; code?: string } | null;
  const code = e?.code ?? "";
  if (KNOWN_CODES.has(code)) return `catalog.error.${code}`;
  if (code === "plan_limit") return "catalog.error.plan_limit";
  if (e?.status === 403) return "catalog.error.forbidden";
  if (e?.status === 404) return "catalog.error.notfound";
  if (e?.status === 400) return "catalog.error.invalid";
  return "catalog.error.action";
}

/** Whether the screen shows the catalog at all: everybody reads it, so it is only empty text when nothing is published. */
export const catalogEmpty = (d: CatalogData): boolean => groupItems(d.items).published.length === 0 && d.items.length === 0;
