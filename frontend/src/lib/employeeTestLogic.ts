/**
 * Pure helpers of "Prueba de empleado" (backend/internal/employeetest, backend/internal/api/employee_tests.go).
 * The owner writes 3 to 10 real cases for an agent, runs them (always as a rehearsal: nothing external is executed)
 * and reads a plain pass / fail per case. No React, no network.
 */

export type Verdict = "pass" | "fail" | "ungraded" | "skipped";
export type RunStatus = "done" | "incomplete";

export interface TestCase { id: string; agent_id: string; title: string; prompt: string; must: string; must_not: string; created_at: string; updated_at: string }
export interface CaseDraft { title: string; prompt: string; must: string; must_not: string }
export interface Would { tool: string; action: string; recipients?: string[]; preview?: Record<string, string>; risk?: string }
export interface CaseResult {
  case_id: string; title: string; prompt: string; must: string; must_not: string;
  verdict: Verdict; reason: string; code?: string; output: string; would: Would[]; request_id?: string; cost_usd: number;
}
export interface TestRun {
  id: string; agent_id: string; status: RunStatus; total: number; passed: number; failed: number; unfinished: number; score: number;
  estimate_usd: number; cap_usd: number; cost_usd: number; results: CaseResult[]; created_by: string; created_at: string; finished_at: string;
}
export interface Progress { run_id: string; total: number; done: number; started_by: string; started_at: string }
export interface Overview {
  cases: TestCase[]; runs: TestRun[]; running: Progress | null;
  limits: { min_cases: number; max_cases: number; title: number; prompt: number; criterion: number };
}
export interface Estimate { cases: number; per_case_usd: number; estimate_usd: number; cap_usd: number; can_run: boolean; blocked?: string }

/** The four example groups of roles that have their own ready-made cases; every other role gets the generic ones. */
export type ExampleGroup = "sales" | "finance" | "hr" | "legal" | "operations" | "assistant" | "generic";

const GROUP_OF_ROLE: Record<string, ExampleGroup> = {
  sales: "sales", accounting: "finance", finance_treasury: "finance", hr: "hr", legal: "legal",
  operations: "operations", project_manager: "operations", assistant: "assistant",
};

export function exampleGroup(role: string | undefined | null): ExampleGroup {
  return GROUP_OF_ROLE[String(role ?? "").toLowerCase()] ?? "generic";
}

export const EXAMPLES_PER_ROLE = 3;

/** The i18n keys of the three ready examples of a role: prompt, what it must contain and what it must not do. */
export function exampleKeys(role: string | undefined | null): { prompt: string; must: string; must_not: string }[] {
  const g = exampleGroup(role);
  return Array.from({ length: EXAMPLES_PER_ROLE }, (_, i) => ({
    prompt: `empTest.ex.${g}.${i + 1}.prompt`, must: `empTest.ex.${g}.${i + 1}.must`, must_not: `empTest.ex.${g}.${i + 1}.mustNot`,
  }));
}

/** An example is already a case when a saved case has the same request (so it is not offered twice). */
export function remainingExamples<T extends { prompt: string }>(examples: T[], cases: Pick<TestCase, "prompt">[], resolve: (e: T) => string): T[] {
  const have = new Set(cases.map((c) => c.prompt.trim().toLowerCase()));
  return examples.filter((e) => !have.has(resolve(e).trim().toLowerCase()));
}

/** A draft can be saved when it has a request and at least one of "must contain" / "must not do". */
export function draftError(d: CaseDraft, limits: { prompt: number; criterion: number }): "prompt" | "criteria" | "too_long" | null {
  if (!d.prompt.trim()) return "prompt";
  if (!d.must.trim() && !d.must_not.trim()) return "criteria";
  if (d.prompt.length > limits.prompt || d.must.length > limits.criterion || d.must_not.length > limits.criterion) return "too_long";
  return null;
}

/** How many more cases are needed before the test can run (0 = enough). */
export function casesMissing(n: number, min: number): number {
  return Math.max(0, min - n);
}

export type RunBlock = "few_cases" | "running" | "stopped" | null;

/** Why the "Ejecutar prueba" button is off, if it is. */
export function runBlock(o: Pick<Overview, "cases" | "running" | "limits">, est: Pick<Estimate, "can_run"> | null): RunBlock {
  if (o.running) return "running";
  if (o.cases.length < o.limits.min_cases) return "few_cases";
  if (est && !est.can_run) return "stopped";
  return null;
}

/** Cost in dollars for people: under a cent says so, otherwise two decimals up to a few cents, then cents. */
export function costText(usd: number | null | undefined): string {
  if (usd == null || !Number.isFinite(usd) || usd <= 0) return "$0";
  if (usd < 0.01) return "< $0.01";
  return `$${usd < 1 ? usd.toFixed(2) : usd.toFixed(2)}`;
}

export type ScoreTone = "good" | "mixed" | "bad";

/** Same bars the trust ladder reads: 80+ is a pass, under 50 a failure. */
export function scoreTone(score: number): ScoreTone {
  return score >= 80 ? "good" : score < 50 ? "bad" : "mixed";
}

/** "2 de 3" style tally of a run, graded cases only. */
export function gradedOf(r: Pick<TestRun, "passed" | "failed">): { passed: number; graded: number } {
  return { passed: r.passed, graded: r.passed + r.failed };
}

/** i18n key of a system-written reason (the grader's own sentence has no code). "" when the result has none to translate. */
export function codeKey(code: string | undefined): string {
  if (!code) return "";
  if (code.startsWith("blocked:")) return "empTest.code.blocked";
  return `empTest.code.${code}`;
}

/** Whether a finished run counts as evidence for the trust ladder (complete and at least `min` graded cases). */
export function countsAsEvidence(r: Pick<TestRun, "status" | "passed" | "failed">, min: number): boolean {
  return r.status === "done" && r.passed + r.failed >= min;
}

/** What it would have done, in one readable line ("email · send → ana@x.com"). */
export function wouldLine(w: Would): string {
  const to = w.recipients && w.recipients.length > 0 ? ` → ${w.recipients.slice(0, 3).join(", ")}` : "";
  return `${w.tool} · ${w.action}${to}`;
}

/** Progress of a running test as a whole percentage. */
export function progressPct(p: Pick<Progress, "done" | "total"> | null): number {
  if (!p || p.total <= 0) return 0;
  return Math.min(100, Math.round((100 * p.done) / p.total));
}
