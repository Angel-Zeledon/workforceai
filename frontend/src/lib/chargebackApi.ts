import { MOCK } from "./config";
import { call } from "./api";
import { download } from "../components/admin/governanceApi";
import type { CbLogEntry, CbReport, CbView, SharedRule } from "./chargebackLogic";

/** «Imputación». Contract: backend/internal/api/chargeback.go. The server decides who may see, set, close or export. */

let mockRule: SharedRule = "by_usage";
let mockClosed: Record<string, { by: string; at: string }> = {};
let mockLog: CbLogEntry[] = [];
const mockCentres: Record<string, { code: string; gl: string }> = { ventas: { code: "CC-200", gl: "6200" }, legal: { code: "CC-300", gl: "" } };

function mockReport(period: string): CbReport {
  const base = [
    { id: "general", name: "General", headcount: 21, direct: 1800 },
    { id: "ventas", name: "Ventas", headcount: 8, direct: 5200 },
    { id: "legal", name: "Legal", headcount: 4, direct: 2300 },
    { id: "contabilidad", name: "Contabilidad", headcount: 3, direct: 0 },
  ];
  const weight = (id: string) => (mockRule === "by_usage" ? base.find((b) => b.id === id)!.direct : mockRule === "by_headcount" ? base.find((b) => b.id === id)!.headcount : 0);
  const recv = base.filter((b) => b.id !== "general");
  const wsum = recv.reduce((a, b) => a + weight(b.id), 0);
  const pool = 1800;
  const depts = base.map((b) => {
    const shared = b.id === "general" ? (wsum > 0 ? -pool : 0) : wsum > 0 ? Math.round((pool * weight(b.id)) / wsum * 100) / 100 : 0;
    const c = mockCentres[b.id];
    return { id: b.id, name: b.name, centre: c?.code ?? "", gl_account: c?.gl ?? "", headcount: b.headcount, direct: b.direct, shared, late: 0, total: Math.round((b.direct + shared) * 100) / 100 };
  });
  const lines = depts.flatMap((d) => [
    ...(d.direct ? [{ department_id: d.id, department_name: d.name, agent_id: `${d.id}-1`, agent_name: "Asistente", kind: "agents", amount: Math.round(d.direct * 0.7) }, { department_id: d.id, department_name: d.name, agent_id: `${d.id}-2`, agent_name: "Analista", kind: "agents", amount: d.direct - Math.round(d.direct * 0.7) }] : []),
    ...(d.shared ? [{ department_id: d.id, department_name: d.name, kind: d.id === "general" ? "shared_out" : "shared", amount: d.shared }] : []),
  ]);
  const centres = Object.values(depts.reduce<Record<string, { code: string; gl_account: string; departments: string[]; total: number }>>((acc, d) => {
    if (!d.centre) return acc;
    const c = acc[d.centre] ?? { code: d.centre, gl_account: d.gl_account, departments: [], total: 0 };
    c.departments.push(d.id); c.total = Math.round((c.total + d.total) * 100) / 100;
    acc[d.centre] = c; return acc;
  }, {}));
  const closed = mockClosed[period];
  return {
    period, from: `${period}-01T00:00:00Z`, to: `${period}-28T00:00:00Z`, currency: "MXN", status: closed ? "closed" : "open", ...(closed ? { closed_at: closed.at, closed_by: closed.by } : {}),
    rule: mockRule, total: Math.round(depts.reduce((a, d) => a + d.total, 0) * 100) / 100, shared_pool: pool, unallocated: wsum > 0 ? 0 : pool,
    missing: depts.filter((d) => d.total !== 0 && !d.centre).length, departments: depts, lines, centres,
  };
}

export const chargebackApi = {
  report: async (period: string): Promise<CbView> => {
    if (MOCK) return { report: mockReport(period), scope: "all", can_set_centres: true, can_close: true, can_set_rule: true, can_export: true };
    return call<CbView>("GET", `/chargeback/report?period=${encodeURIComponent(period)}`);
  },
  history: async (): Promise<{ closed: { period: string; total: number; currency: string; closed_at: string; closed_by: string }[]; log: CbLogEntry[] }> => {
    if (MOCK) return { closed: [], log: mockLog };
    return call("GET", "/chargeback/periods");
  },
  setCentre: async (dept: string, code: string, glAccount: string): Promise<void> => {
    if (MOCK) { if (code.trim()) mockCentres[dept] = { code: code.trim(), gl: glAccount.trim() }; else delete mockCentres[dept]; return; }
    await call("PUT", `/chargeback/centres/${encodeURIComponent(dept)}`, { code, gl_account: glAccount });
  },
  setRule: async (rule: SharedRule): Promise<void> => {
    if (MOCK) { mockRule = rule; return; }
    await call("PUT", "/chargeback/rule", { rule });
  },
  close: async (period: string): Promise<void> => {
    if (MOCK) {
      const at = new Date().toISOString();
      mockClosed[period] = { by: "Demo", at };
      mockLog = [{ id: `l${mockLog.length}`, period, action: "close", actor: "Demo", total: mockReport(period).total, currency: "MXN", at }, ...mockLog];
      return;
    }
    await call("POST", `/chargeback/periods/${encodeURIComponent(period)}/close`);
  },
  reopen: async (period: string, reason: string): Promise<void> => {
    if (MOCK) {
      mockLog = [{ id: `l${mockLog.length}`, period, action: "reopen", actor: "Demo", reason, total: mockReport(period).total, currency: "MXN", at: new Date().toISOString() }, ...mockLog];
      mockClosed = Object.fromEntries(Object.entries(mockClosed).filter(([k]) => k !== period));
      return;
    }
    await call("POST", `/chargeback/periods/${encodeURIComponent(period)}/reopen`, { reason });
  },
  /** Saves the closed month for the ERP (csv or json), with the access token. */
  export: async (period: string, format: "csv" | "json"): Promise<void> => {
    if (MOCK) throw new Error("export is not available in the demo");
    await download(`/chargeback/periods/${encodeURIComponent(period)}/export?format=${format}`, `imputacion-${period}.${format}`);
  },
};
