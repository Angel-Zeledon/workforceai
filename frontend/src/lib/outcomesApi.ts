import { call } from "./api";
import { MOCK } from "./config";
import { ALL_KIND, type OutcomeBaseline, type OutcomeDept, type OutcomeGroup, type OutcomeMeasures, type OutcomeReport } from "./outcomesLogic";

/** Contract: backend/internal/api/outcomes.go. */
export interface BaselineInput { office: string; kind: string; baseline_hours: number; target_hours: number | null; note: string }
export interface UsageDetail { enabled: boolean; legal_basis?: string; min_group?: number; updated_by?: string; updated_at?: string }

// Demo state: the baselines the leader enters and the per-person detail switch live in memory.
const demoBaselines = new Map<string, OutcomeBaseline>();
let demoDetail: UsageDetail = { enabled: false };

export const outcomesApi = {
  report: (days: number, office: string): Promise<OutcomeReport> => {
    if (MOCK) return Promise.resolve(mockReport(days, office));
    const q = new URLSearchParams({ days: String(days) });
    if (office) q.set("office", office);
    return call<OutcomeReport>("GET", `/direction/outcomes?${q}`);
  },
  saveBaseline: async (b: BaselineInput): Promise<void> => {
    if (MOCK) { demoBaselines.set(`${b.office}|${b.kind}`, { baseline_hours: b.baseline_hours, target_hours: b.target_hours, note: b.note, change_pct: null }); return; }
    await call("PUT", "/direction/outcomes/baselines", b);
  },
  removeBaseline: async (office: string, kind: string): Promise<void> => {
    if (MOCK) { demoBaselines.delete(`${office}|${kind}`); return; }
    await call("DELETE", `/direction/outcomes/baselines?${new URLSearchParams({ office, kind })}`);
  },
  usageDetail: (): Promise<UsageDetail> => (MOCK ? Promise.resolve({ ...demoDetail }) : call<UsageDetail>("GET", "/settings/usage-detail")),
  saveUsageDetail: async (enabled: boolean, legalBasis: string, minGroup = 0): Promise<UsageDetail> => {
    if (MOCK) { demoDetail = { enabled, legal_basis: enabled ? legalBasis : "", min_group: minGroup || 5 }; return { ...demoDetail }; }
    return call<UsageDetail>("PUT", "/settings/usage-detail", { enabled, legal_basis: legalBasis, min_group: minGroup });
  },
};

const measures = (cases: number, o: Partial<OutcomeMeasures> = {}): OutcomeMeasures => ({
  cases, done: cases, unattended: 0, exceptions: 0, reworked: 0, few: cases < 5, cycle_median_hours: null, cycle_p90_hours: null, unattended_pct: null,
  exception_pct: null, rework_pct: null, on_time_cases: 0, on_time_pct: null, ...o,
});
const rich = (cases: number, median: number, un: number, o: Partial<OutcomeMeasures> = {}): OutcomeMeasures =>
  measures(cases, { cycle_median_hours: median, cycle_p90_hours: Math.round(median * 2.4 * 10) / 10, unattended_pct: un, exception_pct: Math.round((100 - un) / 2 * 10) / 10,
    rework_pct: Math.round((100 - un) / 2 * 10) / 10, unattended: Math.round(cases * un / 100), ...o });

/** Demo: Ventas has a baseline and enough cases, Legal has too few, Contabilidad is private (figures of the department only). */
function mockReport(days: number, office: string): OutcomeReport {
  const withBase = (office: string, g: OutcomeGroup, kind: string): OutcomeGroup => {
    const b = demoBaselines.get(`${office}|${kind}`);
    if (!b) return { ...g, baseline: null };
    const m = g.measures.cycle_median_hours;
    return { ...g, baseline: { ...b, change_pct: m == null ? null : Math.round(((m - b.baseline_hours) * 100 / b.baseline_hours) * 10) / 10 } };
  };
  const depts: OutcomeDept[] = [
    { ...withBase("ventas", { id: "ventas", name: "Ventas", measures: rich(46, 20, 78), trend: { cycle_pct: -12.5, unattended_points: 6, exception_points: -3 }, baseline: null }, ALL_KIND),
      counts_only: false,
      agents: [
        { id: "ventas-1", name: "Asistente de ventas", measures: rich(31, 18, 84), trend: { cycle_pct: -8, unattended_points: 4, exception_points: -2 }, baseline: null },
        { id: "ventas-2", name: "Redactor de propuestas", measures: rich(15, 26, 66), trend: null, baseline: null },
      ],
      kinds: [
        withBase("ventas", { id: "propuesta", name: "Propuesta comercial", measures: rich(22, 30, 72, { on_time_cases: 22, on_time_pct: 86.4 }), trend: null, baseline: null }, "propuesta"),
        withBase("ventas", { id: "seguimiento", name: "Seguimiento de clientes", measures: rich(24, 6, 90), trend: null, baseline: null }, "seguimiento"),
      ] },
    { id: "legal", name: "Legal", measures: measures(3), trend: null, baseline: null, counts_only: false,
      agents: [{ id: "legal-1", name: "Revisor de contratos", measures: measures(3), trend: null, baseline: null }], kinds: [] },
    { id: "contabilidad", name: "Contabilidad", measures: rich(18, 9, 70), trend: null, baseline: null, counts_only: true, agents: [], kinds: [] },
  ];
  return { days, min_cases: 5, departments: office ? depts.filter((d) => d.id === office) : depts };
}
