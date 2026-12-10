import type { Environments, EvalRun, Promotion } from "./almApi";

/** Decisions of the "Entornos y evaluaciones" card; the server decides everything, this only explains it. */

/** Which i18n key explains a refused call. Never a code on screen: unknown codes fall back to a generic sentence. */
export function errorKey(code: string | undefined, status?: number): string {
  switch (code) {
    case "gate_failed": return "alm.err.gate";
    case "stale_version": case "production_moved": case "target_gone": return "alm.err.stale";
    case "own_request": return "alm.err.ownRequest";
    case "own_change": return "alm.err.ownChange";
    case "override_not_allowed": return "alm.err.override";
    case "already_pending": return "alm.err.pending";
    case "not_in_test": return "alm.err.notInTest";
    case "changed_since_test": return "alm.err.changedSinceTest";
    case "already_in_production": return "alm.err.inProduction";
    case "already_running": return "alm.err.running";
    case "cost_above_limit": return "alm.err.cost";
    default: return status === 403 ? "alm.err.forbidden" : "alm.err.generic";
  }
}

/** The step the draft is at (by fingerprint, not by version number). */
export function stage(e: Pick<Environments, "draft" | "test" | "production">): "draft" | "test" | "production" {
  if (e.production && e.production.config_hash === e.draft.config_hash) return "production";
  if (e.test && e.test.config_hash === e.draft.config_hash) return "test";
  return "draft";
}

/** The newest run per set (runs come newest first). */
export function lastRunBySet(runs: EvalRun[]): Record<string, EvalRun> {
  const out: Record<string, EvalRun> = {};
  for (const r of runs) if (!out[r.set_id]) out[r.set_id] = r;
  return out;
}

/** What each button may do: the promotion waits for someone else, and a pending request blocks new ones. */
export function actions(e: Environments, me?: string) {
  const p: Promotion | null = e.pending;
  // without knowing who is looking the buttons stay: the server refuses the requester with a plain sentence
  const mine = p && me ? p.requested_by === me : null;
  return {
    toTest: e.can_request && !p && stage(e) === "draft",
    toProduction: e.can_request && !p && stage(e) === "test",
    approve: e.can_decide && !!p && mine !== true,
    reject: e.can_decide && !!p && mine !== true,
    cancel: e.can_request && !!p && mine !== false,
    override: e.can_override && !!p && !!p.gate && !p.gate.passed,
  };
}

export const MIN_OVERRIDE = 15;
export const overrideValid = (reason: string): boolean => reason.trim().length >= MIN_OVERRIDE;
