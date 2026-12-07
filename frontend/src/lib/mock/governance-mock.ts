import type { AgentSpend, DepartmentSpend, Overview, UsageReport, UsageRow } from "@/components/admin/governanceApi";
import { deptStatus } from "@/lib/departmentBudgetLogic";

/** Simulated spend of the month by department (demo mode). Budgets can be edited and are kept until reload. */

const agent = (id: string, name: string, role: string, dept: string, spend: number, cap = 0): AgentSpend => ({ id, name, role, department: dept, month_spend_usd: spend, cap_usd: cap });

const AGENTS: AgentSpend[] = [
  agent("ana", "Ana", "Asistente de ventas", "ventas", 42.8, 60),
  agent("leo", "Leo", "Prospección", "ventas", 31.2),
  agent("rita", "Rita", "Selección de personal", "rrhh", 18.4),
  agent("marco", "Marco", "Conciliaciones", "contabilidad", 9.6, 25),
  agent("sofia", "Sofía", "Contratos", "legal", 4.1),
  agent("gael", "Gael", "Coordinación general", "general", 12.5),
];
const DEPTS: { id: string; name: string }[] = [
  { id: "general", name: "General" }, { id: "rrhh", name: "RR. HH." }, { id: "ventas", name: "Ventas" },
  { id: "contabilidad", name: "Contabilidad" }, { id: "legal", name: "Legal" },
];
const limits: Record<string, number> = { ventas: 90, rrhh: 100, contabilidad: 12 };

export function mockDepartments(only?: string[]): DepartmentSpend[] {
  return DEPTS.filter((d) => !only || only.includes(d.id)).map((d) => {
    const members = AGENTS.filter((a) => a.department === d.id).sort((a, b) => b.month_spend_usd - a.month_spend_usd);
    const spend = Math.round(members.reduce((s, a) => s + a.month_spend_usd, 0) * 100) / 100;
    const limit = limits[d.id] ?? 0;
    const row = { limit_usd: limit, month_spend_usd: spend };
    return { id: d.id, name: d.name, agents: members.length, month_spend_usd: spend, limit_usd: limit,
      used_pct: limit > 0 ? Math.round((spend / limit) * 10000) / 100 : 0, over: limit > 0 && spend >= limit, status: deptStatus(row), members };
  });
}

export function mockOverview(): Overview {
  return { month_start: new Date(Date.UTC(new Date().getUTCFullYear(), new Date().getUTCMonth(), 1)).toISOString(), agents: AGENTS, departments: mockDepartments(),
    retention: { enabled: false, chats_days: 0, files_days: 0, audit_days: 0 }, tokens_active: 0, webhooks: 0 };
}

export function mockSetLimit(dept: string, usd: number) {
  if (usd > 0) limits[dept] = usd; else delete limits[dept];
}

export function mockUsage(by: string): UsageReport {
  const rows: UsageRow[] = by === "department"
    ? mockDepartments().filter((d) => d.month_spend_usd > 0).map((d) => ({ key: d.id, label: d.name, department: d.name, requests: d.agents * 6, calls: d.agents * 40, input_tokens: Math.round(d.month_spend_usd * 90000), output_tokens: Math.round(d.month_spend_usd * 12000), cost_usd: d.month_spend_usd, share_pct: 0 }))
    : AGENTS.map((a) => ({ key: a.id, label: a.name, department: DEPTS.find((d) => d.id === a.department)?.name ?? "", requests: 6, calls: 40, input_tokens: Math.round(a.month_spend_usd * 90000), output_tokens: Math.round(a.month_spend_usd * 12000), cost_usd: a.month_spend_usd, share_pct: 0 }));
  const cost = rows.reduce((s, r) => s + r.cost_usd, 0);
  rows.forEach((r) => { r.share_pct = cost > 0 ? Math.round((r.cost_usd / cost) * 10000) / 100 : 0; });
  rows.sort((a, b) => b.cost_usd - a.cost_usd);
  const sum = (f: (r: UsageRow) => number) => rows.reduce((s, r) => s + f(r), 0);
  const now = new Date().toISOString();
  return { by, from: now, to: now, rows, total: { key: "", label: "total", requests: sum((r) => r.requests), calls: sum((r) => r.calls), input_tokens: sum((r) => r.input_tokens), output_tokens: sum((r) => r.output_tokens), cost_usd: cost, share_pct: 100 } };
}
