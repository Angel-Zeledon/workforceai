import type { Environments, EvalCase, EvalRun, EvalSetInput, Promotion, Requirement } from "./almApi";

/** Decisions of the "Entornos y evaluaciones" card; the server decides everything, this only explains it. */

/** Which i18n key explains a refused call. Never a code on screen: unknown codes fall back to a generic sentence. */
export function errorKey(code: string | undefined, status?: number): string {
  switch (code) {
    case "gate_failed": return "alm.err.gate";
    case "stale_version": case "production_moved": case "target_gone": case "not_a_rollback_target": return "alm.err.stale";
    case "own_request": return "alm.err.ownRequest";
    case "own_change": return "alm.err.ownChange";
    case "override_not_allowed": return "alm.err.override";
    case "already_pending": return "alm.err.pending";
    case "not_in_test": return "alm.err.notInTest";
    case "changed_since_test": return "alm.err.changedSinceTest";
    case "already_in_production": return "alm.err.inProduction";
    case "already_running": return "alm.err.running";
    case "cost_above_limit": return "alm.err.cost";
    case "sole_reason_required": return "alm.err.soleReason";
    case "override_reason_required": return "alm.err.overrideReason";
    case "set_required": return "alm.err.setRequired";
    case "set_other_office": case "set_other_agent": case "agent_other_office": return "alm.err.setOtherOffice";
    case "name_required": return "alm.err.nameRequired";
    case "cases_required": return "alm.err.casesRequired";
    case "prompt_required": return "alm.err.promptRequired";
    case "criteria_required": return "alm.err.criteriaRequired";
    case "score_range": return "alm.err.scoreRange";
    case "too_many_cases": case "too_many_items": case "item_too_long": case "prompt_too_long": case "criteria_too_long": case "title_too_long": case "name_too_long": return "alm.err.tooLong";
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
    // the only person of the direction approves their own request with a written reason (the server decides who that is)
    sole: !!e.sole_approver && !!p && mine !== false,
  };
}

/** Earlier versions production may go back to (newest first): only those older than the one in production. The server
 *  lists them (`rollback_targets`) and re-checks every request; this only drops what is not "earlier". */
export function rollbackTargets(e: Pick<Environments, "production" | "rollback_targets">): number[] {
  const prod = e.production?.version;
  if (!prod) return [];
  return [...new Set(e.rollback_targets ?? [])].filter((v) => v < prod).sort((a, b) => b - a);
}

/** Whether the "Volver a esta versión" buttons can be pressed: whoever may request changes, and nothing else pending. */
export const canRollback = (e: Pick<Environments, "can_request" | "pending">): boolean => e.can_request && !e.pending;

export const MIN_OVERRIDE = 15;
export const overrideValid = (reason: string): boolean => reason.trim().length >= MIN_OVERRIDE;

/** An empty case for the editor. */
export const emptyCase = (): EvalCase => ({ title: "", prompt: "", facts: [], forbidden: [], must_cite: false, rubric: "" });

/** One line per item in the editor, no empty ones, bounded the way the server bounds them. */
export const splitLines = (text: string): string[] => text.split("\n").map((l) => l.trim()).filter(Boolean).slice(0, 10);

/** A case needs a question and at least one way to be graded (a fact, a forbidden text, a citation or a criterion). */
export function caseProblem(c: EvalCase): "prompt" | "criteria" | "" {
  if (!c.prompt.trim()) return "prompt";
  if (c.facts.length === 0 && c.forbidden.length === 0 && !c.must_cite && !c.rubric.trim()) return "criteria";
  return "";
}

/** What stops a set from being saved ("" = nothing). */
export function setProblem(name: string, cases: EvalCase[]): "name" | "cases" | "prompt" | "criteria" | "" {
  if (!name.trim()) return "name";
  if (cases.length === 0) return "cases";
  for (const c of cases) { const p = caseProblem(c); if (p) return p; }
  return "";
}

export function setInput(office: string, name: string, description: string, cases: EvalCase[]): EvalSetInput {
  return { office_id: office, name: name.trim(), description: description.trim(), cases: cases.map((c) => ({ ...c, title: c.title.trim(), prompt: c.prompt.trim(), rubric: c.rubric.trim() })) };
}

export interface OfficeNode { id: string; name: string; parent_id?: string }

/** The department and everything above it, nearest first, ending in the whole company ("general"). */
export function chainOf(office: string, offices: OfficeNode[]): string[] {
  const byId = new Map(offices.map((o) => [o.id, o]));
  const out: string[] = [];
  let cur: string | undefined = office;
  for (let i = 0; cur && i < 20; i++) {
    out.push(cur);
    cur = byId.get(cur)?.parent_id || undefined;
  }
  if (!out.includes("general")) out.push("general");
  return out;
}

export interface RequirementRow { req: Requirement; inherited: boolean; from: string; fromName: string }

/** The requirements that apply to a department: its own and the ones that come down from above (the strictest score of
 *  the same set wins; different sets add up). `from` is where each one was written. */
export function requirementsFor(office: string, offices: OfficeNode[], reqs: Requirement[]): RequirementRow[] {
  const chain = chainOf(office, offices);
  const name = (id: string) => (id === "general" ? "" : offices.find((o) => o.id === id)?.name ?? "");
  const best = new Map<string, Requirement>();
  for (const r of reqs) {
    if (!chain.includes(r.office_id)) continue;
    const cur = best.get(r.set_id);
    if (!cur || r.min_score > cur.min_score) best.set(r.set_id, r);
  }
  return [...best.values()].map((req) => ({ req, inherited: req.office_id !== office, from: req.office_id, fromName: name(req.office_id) }));
}
