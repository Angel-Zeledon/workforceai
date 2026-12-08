/**
 * Client of "Prueba de empleado" (backend/internal/api/employee_tests.go). A test runs every case as a rehearsal:
 * nothing external is executed. In mock mode (NEXT_PUBLIC_MOCK=true) a small in-memory version answers.
 */
import { call } from "./api";
import { MOCK } from "./config";
import type { CaseDraft, CaseResult, Estimate, Overview, Progress, TestCase, TestRun } from "./employeeTestLogic";

export type { CaseDraft, Estimate, Overview, TestCase, TestRun } from "./employeeTestLogic";

const enc = encodeURIComponent;

const real = {
  /** An approved or rejected outcome of the agent's own work becomes a case with one click. */
  fromApproval: (id: string, approvalId: string) => call<TestCase>("POST", `/agents/${enc(id)}/employee-test/cases/from-approval`, { approval_id: approvalId }),
  overview: (id: string) => call<Overview>("GET", `/agents/${enc(id)}/employee-test`),
  saveCase: (id: string, c: CaseDraft, caseId = "") => caseId
    ? call<TestCase>("PUT", `/agents/${enc(id)}/employee-test/cases/${enc(caseId)}`, c)
    : call<TestCase>("POST", `/agents/${enc(id)}/employee-test/cases`, c),
  deleteCase: (id: string, caseId: string) => call<unknown>("DELETE", `/agents/${enc(id)}/employee-test/cases/${enc(caseId)}`),
  estimate: (id: string) => call<Estimate>("POST", `/agents/${enc(id)}/employee-test/estimate`, {}),
  run: (id: string, maxUsd: number) => call<Progress>("POST", `/agents/${enc(id)}/employee-test/run`, { max_usd: maxUsd }),
};

function mockTests(): typeof real {
  const cases = new Map<string, TestCase[]>();
  const runs = new Map<string, TestRun[]>();
  const running = new Map<string, Progress>();
  let seq = 0;
  const now = () => new Date().toISOString();
  const limits = { min_cases: 3, max_cases: 200, title: 120, prompt: 2000, criterion: 1000 };
  return {
    fromApproval: async (id, approvalId) => ({ id: `etc_mock_${++seq}`, agent_id: id, title: "", prompt: approvalId, must: "", must_not: "", created_at: now(), updated_at: now() }),
    overview: async (id) => ({ cases: cases.get(id) ?? [], runs: runs.get(id) ?? [], running: running.get(id) ?? null, limits }),
    saveCase: async (id, c, caseId = "") => {
      const list = cases.get(id) ?? [];
      const found = list.find((x) => x.id === caseId);
      const next: TestCase = { id: found?.id ?? `etc_mock_${++seq}`, agent_id: id, title: c.title || c.prompt.slice(0, 60), prompt: c.prompt,
        must: c.must, must_not: c.must_not, created_at: found?.created_at ?? now(), updated_at: now() };
      cases.set(id, found ? list.map((x) => (x.id === caseId ? next : x)) : [...list, next]);
      return next;
    },
    deleteCase: async (id, caseId) => { cases.set(id, (cases.get(id) ?? []).filter((c) => c.id !== caseId)); return {}; },
    estimate: async (id) => {
      const n = (cases.get(id) ?? []).length;
      return { cases: n, per_case_usd: 0.012, estimate_usd: 0.012 * n, cap_usd: 0.018 * n, can_run: true };
    },
    run: async (id) => {
      const list = cases.get(id) ?? [];
      const p: Progress = { run_id: `etr_mock_${++seq}`, total: list.length, done: 0, started_by: "demo", started_at: now() };
      running.set(id, p);
      setTimeout(() => {
        const results: CaseResult[] = list.map((c, i) => ({
          case_id: c.id, title: c.title, prompt: c.prompt, must: c.must, must_not: c.must_not, verdict: i % 3 === 1 ? "fail" : "pass",
          reason: i % 3 === 1 ? "Promete más de lo que permite la regla." : "Cumple lo que pediste.", output: "Respuesta simulada.",
          would: [{ tool: "email", action: "send", recipients: ["cliente@ejemplo.com"] }], cost_usd: 0.01,
        }));
        const passed = results.filter((r) => r.verdict === "pass").length;
        const failed = results.length - passed;
        const run: TestRun = { id: p.run_id, agent_id: id, status: "done", total: results.length, passed, failed, unfinished: 0,
          score: results.length ? Math.round((100 * passed) / results.length) : 0, estimate_usd: 0.012 * results.length, cap_usd: 0.018 * results.length,
          cost_usd: 0.01 * results.length, results, created_by: "demo", created_at: p.started_at, finished_at: now() };
        runs.set(id, [run, ...(runs.get(id) ?? [])]);
        running.delete(id);
      }, 1500);
      return p;
    },
  };
}

export const employeeTestApi: typeof real = MOCK ? mockTests() : real;
