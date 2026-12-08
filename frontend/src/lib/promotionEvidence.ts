/**
 * Evidence for raising an agent's autonomy (docs/auditoria-negocio/modelo-de-trabajo.md, error 3). Pure helpers: the server
 * decides; these only say it in plain words. The pass rate always travels with its sample size ("19 de 20 casos bien"),
 * never as a bare percentage. No React, no network.
 */

export interface Sample { good: number; of: number; needed: number }
export interface EvidenceCriterion { key: string; status: "met" | "unmet" | "not_available"; info?: boolean; sample?: Sample; value: number | null }

/** The sentence of a criterion that carries a sample, as an i18n key and its values; null when it has none. */
export function sampleText(c: Pick<EvidenceCriterion, "key" | "sample">): { key: string; vars: Record<string, number> } | null {
  const s = c.sample;
  if (!s) return null;
  const vars = { good: s.good, of: s.of, needed: s.needed };
  if (c.key === "real_cases") return { key: "evidence.sample.real", vars };
  if (c.key === "shadow") return { key: s.of < s.needed ? "evidence.sample.shadow_few" : "evidence.sample.shadow", vars };
  return { key: s.of < s.needed ? "evidence.sample.cases_few" : "evidence.sample.cases", vars };
}

/** Criteria shown in the card: the ones that decide first, the information-only ones last. */
export function orderCriteria<T extends Pick<EvidenceCriterion, "info">>(cs: T[]): T[] {
  return [...cs.filter((c) => !c.info), ...cs.filter((c) => c.info)];
}

/** The label key of a criterion: the evidence rules have their own words; the rest keep the ladder's. */
export const criterionKey = (key: string) =>
  key === "real_cases" || key === "shadow" ? `evidence.criterion.${key}` : `trust.criterion.${key}`;

/** The label key of a reason or trigger of a proposal. */
export const triggerKey = (key: string) =>
  key === "rejected_after_promotion" || key === "regression_failed" ? `evidence.trigger.${key}` : `trust.trigger.${key}`;

export interface ShadowEvidence { target: number; done: number; agreed: number; hasty: number; open: number }
export interface ShadowCaseView {
  id: string; status: "open" | "answered" | "compared"; prompt: string; answer?: string; agreed?: boolean | null;
  proposal?: { tool: string; action: string; recipients?: string[]; preview?: Record<string, string> }[]; hasty?: boolean;
}

/** "12 de 20 tareas comparadas": the progress of shadow mode, as key and values. */
export function shadowProgress(e: Pick<ShadowEvidence, "target" | "done" | "agreed">): { key: string; vars: Record<string, number> } {
  return { key: e.done === 0 ? "evidence.shadow.progress0" : "evidence.shadow.progress", vars: { done: e.done, target: e.target, agreed: e.agreed } };
}

/** The step of the blind comparison a case is in: the person writes first, then sees the proposal, then compares. */
export function shadowStep(c: Pick<ShadowCaseView, "status"> | null | undefined): "idle" | "write" | "compare" | "done" {
  if (!c) return "idle";
  return c.status === "open" ? "write" : c.status === "answered" ? "compare" : "done";
}

/** An answer may be sent when it has real content (the server needs 3 characters at least). */
export const canSendAnswer = (text: string) => text.trim().length >= 3;

/** Whole days left of an exception that raises autonomy (null: it does not expire). */
export function daysLeft(expiresAt: string | undefined | null, now: number = Date.now()): number | null {
  if (!expiresAt) return null;
  const t = Date.parse(expiresAt);
  if (Number.isNaN(t) || t <= 0) return null;
  return Math.ceil((t - now) / 86_400_000);
}

export type ExceptionState = "active" | "proposed" | "expired";

/** What the permissions screen says of an exception: its state key and values; null for one that does not expire. */
export function exceptionStatus(state: string | undefined, expiresAt: string | undefined, now: number = Date.now()): { key: string; vars: Record<string, number> } | null {
  if (state === "proposed") return { key: "evidence.exception.proposed", vars: {} };
  if (state === "expired") return { key: "evidence.exception.expired", vars: {} };
  const d = daysLeft(expiresAt, now);
  if (d === null) return null;
  return { key: d <= 7 ? "evidence.exception.ending" : "evidence.exception.until", vars: { days: Math.max(0, d) } };
}

/** Title of a "Te necesitan" item about a permission exception (state: expiring | expired | proposed | renewal). */
export function expiryTitleKey(state: string | undefined): string {
  return state === "expired" ? "evidence.needs.expired" : state === "proposed" ? "evidence.needs.proposed" : state === "renewal" ? "evidence.needs.renewal" : "evidence.needs.expiring";
}
