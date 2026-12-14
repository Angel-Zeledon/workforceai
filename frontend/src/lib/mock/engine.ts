/**
 * Mock backend (NEXT_PUBLIC_MOCK=true). Simulates the Go backend locally: same REST shapes and the same
 * WebSocket frames/payloads as docs/SPEC.md, including the scripted $50,000 proposal scenario.
 * The frontend never special-cases it: frames go through the same store.apply() as the real WS.
 */
import { MockRoles } from "./roles-mock";
import type {
  ActivityItem, Agent, AgentState, Approval, Conversation, MemoryItem, Message, MessageKind,
  FileRef, HelperGroup, Metrics, PlanTask, Report, Request, StructuredOutput, Task, WsFrame,
} from "../types";
import { MockArtifacts } from "./artifacts-mock";
import { MockOrgConfig } from "./orgconfig-mock";
import { MockOrgChart } from "./orgchart-mock";
import { MockConnections } from "./connections-mock";
import { MockChat } from "./chat-mock";
import { MockChatHistory } from "./chats-mock";
import { MockCommands } from "./commands-mock";
import { MockRewards } from "./rewards-mock";

import { MockInbox } from "./inbox-mock";
import { mockQuality } from "./quality-mock";
import { mockTrust } from "./trust-mock";
import { MockRituals } from "./rituals-mock";
import { MockPermissions } from "./permissions-mock";
import { mockAway, mockAwayDismiss, overnightApproval } from "./away-mock";
import { MockShield } from "./shield-mock";
import { MockRehearsal } from "./rehearsal-mock";
import { MockInitiatives } from "./initiative-mock";
import { mockNeedsYou } from "./needsyou-mock";
import { CONFIG_SIGNALS, SIGNAL_FIELDS } from "../initiativeLogic";
import { MockStalls } from "./watchdog-mock";
import { MockAgentHistory } from "./agent-history-mock";
import { MockPositions } from "./positions-mock";
import { MockCapabilities } from "./capabilities-mock";
import { MockRequestLibrary } from "./request-library-mock";
import { MockCustomers } from "./customers-mock";
import { MockGoals } from "./goals-mock";
import { MockHelpers } from "./helpers-mock";
import { tr } from "../i18n-core";
import { draftSlug } from "./draft";
import type { RequestAudit, TaskAudit } from "../auditLogic";
import { demoEvidence } from "./evidence-mock";
import type { ReportEvidence } from "../evidenceLogic";
import { MockDebates } from "./debates-mock";
import { mockOfficeWorld } from "./agent-offices-mock";

/** Card of the draft an agent leaves on its desk after a task (the mock drive creates the same path). */
const draftRef = (agentId: string, title: string): FileRef => {
  const slug = draftSlug(title);
  return { path: `/Agents/${agentId}/${slug}.md`, name: `${slug}.md`, mime: "text/markdown", version: 1, action: "write" };
};

const ORG = "00000000-0000-0000-0000-000000000001";
let seq = 0;
const uid = (p: string) => `${p}-${Date.now().toString(36)}${(seq++).toString(36)}`;
const nowIso = () => new Date().toISOString();

class Cancelled extends Error {}

interface TaskSpec {
  key: string; agent: string; title: string; desc: string; secs: number; deps: string[];
  activities: string[];
  consult?: { to: string; q: string; a: string };
  approval?: { action: string; title: string; details: string; risk: "low" | "medium" | "high" };
  reviewing?: boolean;
  /** demo: the agent hits its budget cap in the middle of this task and waits (budget.exceeded -> budget.resumed) */
  budgetPause?: boolean;
  fail?: string;
  out: Partial<StructuredOutput>;
}

const SEED_AGENTS: Omit<Agent, "state" | "activity" | "current_task_id" | "progress">[] = [
  { id: "sales", name: "Valeria Ríos", role: "sales", title: "Gerente de Ventas", description: "Gestiona pipeline, cuentas clave y propuestas comerciales.", tools: ["crm.read", "proposal.draft", "email.send"], permissions: ["read:crm", "draft:proposal", "send:proposal (approval)"], autonomy: "approve_each", metrics: { tasks_completed: 0, tasks_pending: 0, avg_seconds: 0, cost_usd: 0 } },
  { id: "hr", name: "Marcos Peña", role: "hr", title: "Recursos Humanos", description: "Perfiles, contratación, clima y políticas internas.", tools: ["ats.read", "payroll.read"], permissions: ["read:hr", "draft:job_post"], autonomy: "suggest", metrics: { tasks_completed: 0, tasks_pending: 0, avg_seconds: 0, cost_usd: 0 } },
  { id: "legal", name: "Elena Castro", role: "legal", title: "Abogada", description: "Revisión de contratos, cumplimiento y riesgo legal.", tools: ["contracts.read", "clauses.search"], permissions: ["read:contracts", "draft:review"], autonomy: "approve_each", metrics: { tasks_completed: 0, tasks_pending: 0, avg_seconds: 0, cost_usd: 0 } },
  { id: "accounting", name: "Tomás Vidal", role: "accounting", title: "Contador", description: "Márgenes, costos, flujo de caja y presupuesto.", tools: ["ledger.read", "margin.calc"], permissions: ["read:finance"], autonomy: "rules", metrics: { tasks_completed: 0, tasks_pending: 0, avg_seconds: 0, cost_usd: 0 } },
  { id: "analyst", name: "Nadia Ortega", role: "analyst", title: "Analista", description: "Analítica de negocio, rentabilidad y escenarios.", tools: ["bi.query", "forecast.run"], permissions: ["read:analytics"], autonomy: "autonomous", metrics: { tasks_completed: 0, tasks_pending: 0, avg_seconds: 0, cost_usd: 0 } },
  { id: "operations", name: "Iván Duarte", role: "operations", title: "Operaciones", description: "Capacidad, entrega, proveedores y logística.", tools: ["capacity.read", "schedule.read"], permissions: ["read:ops"], autonomy: "rules", metrics: { tasks_completed: 0, tasks_pending: 0, avg_seconds: 0, cost_usd: 0 } },
  { id: "assistant", name: "Sofía Lara", role: "assistant", title: "Secretaria / Asistente Ejecutivo", description: "Recibe pedidos, coordina al equipo y consolida informes.", tools: ["planner", "report.build"], permissions: ["delegate", "read:all"], autonomy: "autonomous", metrics: { tasks_completed: 0, tasks_pending: 0, avg_seconds: 0, cost_usd: 0 } },
];

const SEED_MEMORY: Record<string, MemoryItem[]> = {
  sales: [{ key: "cliente_clave", value: "Grupo Alfa — cuenta estratégica, contacto: dirección comercial", scope: "org" }, { key: "descuento_max", value: "12% sin aprobación del director", scope: "org" }],
  hr: [{ key: "tiempo_contratacion", value: "Promedio 3-4 semanas para perfiles senior", scope: "org" }, { key: "banda_salarial", value: "Senior ops: $3,600-$4,200 mensuales", scope: "agent" }],
  legal: [{ key: "plantilla_contrato", value: "MSA v3.2 con cláusula de penalización estándar 2% semanal", scope: "org" }],
  accounting: [{ key: "margen_objetivo", value: "Margen mínimo aceptable: 22%", scope: "org" }, { key: "costo_hora", value: "Costo cargado por hora de consultoría: $48", scope: "agent" }],
  analyst: [{ key: "modelo_rentabilidad", value: "Modelo v2: margen = (ingreso - costo directo - capacidad) / ingreso", scope: "agent" }],
  operations: [{ key: "capacidad_actual", value: "86% de utilización del equipo de entrega", scope: "org" }],
  assistant: [{ key: "preferencia_informe", value: "Informes ejecutivos con resumen, riesgos y siguientes pasos", scope: "org" }],
};

const out = (o: Partial<StructuredOutput>): Partial<StructuredOutput> => o;

export function buildPlan(text: string): TaskSpec[] {
  const t = text.toLowerCase();
  if (/50[, ]?000|propuesta|cliente|cotiz|proposal|\bquote/.test(t)) {
    return [
      { key: "t1", agent: "sales", title: "Analizar cliente y requerimientos", desc: "Perfilar al cliente y alcance de la propuesta de $50,000.", secs: 5, deps: [], activities: ["Revisando historial del cliente", "Mapeando requerimientos", "Estimando alcance y precio"], out: out({ summary: "Cliente Grupo Alfa: alcance de 6 meses, ticket de $50,000, decisor identificado.", findings: ["Cliente recurrente con buen historial de pago", "Pide entrega en 8 semanas", "Margen objetivo comercial: 31%"], metrics: { ticket: "$50,000", margen_estimado: "31%" }, recommendations: ["Preparar propuesta por fases"], confidence: 0.86 }) },
      { key: "t2", agent: "legal", title: "Revisar términos del contrato", desc: "Revisar cláusulas de penalización, SLA y responsabilidad.", secs: 6, deps: ["t1"], reviewing: true, activities: ["Leyendo borrador de contrato", "Comparando contra plantilla MSA", "Marcando cláusulas de riesgo"],
        consult: { to: "sales", q: "¿El cliente exige penalización por retraso en la entrega?", a: "Sí, pidió 2% semanal con tope del 10% sobre el valor total." },
        out: out({ summary: "Contrato aceptable con dos ajustes: tope de penalización y cláusula de cambio de alcance.", findings: ["Penalización 2%/semana con tope 10% (aceptable)", "Falta cláusula de cambio de alcance", "Propiedad intelectual sin conflictos"], recommendations: ["Agregar cláusula de cambio de alcance", "Limitar responsabilidad al monto del contrato"], confidence: 0.82 }) },
      { key: "t3", agent: "accounting", title: "Calcular margen real de la propuesta", desc: "Recalcular el margen con costos de capacidad y descuentos.", secs: 6, deps: ["t1"], activities: ["Cargando costos directos", "Aplicando descuento por volumen", "Recalculando margen"],
        consult: { to: "operations", q: "¿Cuál es el costo real de capacidad adicional para esta entrega?", a: "Dos contrataciones senior, cerca de $7,800 al mes cargado." },
        out: out({ summary: "El margen real es 24%, no 31%: el costo de capacidad adicional lo reduce 7 puntos.", findings: ["Margen presentado: 31%", "Margen real tras capacidad: 24%", "Sigue sobre el mínimo de 22%", "Costo de capacidad adicional: $7,800 al mes"], metrics: { margen_presentado: "31%", margen_real: "24%", costo_capacidad_mensual: "$7,800" }, evidence: ["Libro mayor Q3", "Costo cargado por hora $48"], recommendations: ["Aprobar solo si el margen se mantiene ≥ 22%"], confidence: 0.9 }) },
      { key: "t4", agent: "analyst", title: "Analizar rentabilidad y escenarios", desc: "Modelar escenarios optimista, base y adverso.", secs: 7, deps: ["t1"], activities: ["Construyendo modelo de rentabilidad", "Corriendo escenarios", "Calculando sensibilidad"],
        consult: { to: "accounting", q: "¿Confirmas el margen del 24% para el escenario base?", a: "Confirmado: 24% tras costos de capacidad y descuento por volumen." },
        out: out({ summary: "Escenario base rentable (24%); el adverso cae a 17% si el retraso supera 3 semanas.", findings: ["Base: 24% margen, retorno en 5 meses", "Adverso: 17% si hay retraso > 3 semanas", "Optimista: 28%"], hypotheses: ["El retraso depende de la velocidad de contratación"], metrics: { base: "24%", adverso: "17%", optimista: "28%" }, recommendations: ["Incluir hitos con pago parcial"], confidence: 0.78 }) },
      { key: "t5", agent: "operations", title: "Evaluar capacidad de entrega", desc: "Verificar si el equipo puede cumplir el plazo de 8 semanas.", secs: 6, deps: ["t1"], activities: ["Revisando carga actual (86%)", "Simulando asignación de equipo", "Calculando brecha de capacidad"],
        consult: { to: "hr", q: "¿En cuánto tiempo podemos contratar 2 personas senior?", a: "Entre 3 y 4 semanas con el pipeline actual de candidatos." },
        out: out({ summary: "No hay capacidad suficiente: se necesita contratar 2 personas para cumplir 8 semanas.", findings: ["Utilización actual 86%", "Brecha: 2 perfiles senior", "Contratación toma 3-4 semanas"], metrics: { brecha_personas: 2, utilizacion: "86%" }, recommendations: ["Iniciar reclutamiento en paralelo a la firma"], suggested_tasks: ["Abrir 2 vacantes senior"], confidence: 0.84 }) },
      { key: "t6", agent: "sales", title: "Preparar y enviar propuesta", desc: "Redactar la propuesta final con los hallazgos y enviarla al cliente.", secs: 5, deps: ["t2", "t3", "t4", "t5"], reviewing: true, activities: ["Integrando hallazgos del equipo", "Redactando propuesta", "Revisión final de la propuesta"],
        approval: { action: "send_proposal", title: "Enviar propuesta de $50,000 a Grupo Alfa", details: "Propuesta final: ticket $50,000, margen real 24%, penalización 2%/semana tope 10%, entrega en 8 semanas sujeta a 2 contrataciones.", risk: "high" },
        out: out({ summary: "Propuesta final lista y enviada a Grupo Alfa tras la aprobación.", findings: ["Margen real 24% incluido en el análisis interno", "Cláusula de cambio de alcance agregada"], recommendations: ["Dar seguimiento en 3 días"], confidence: 0.88 }) },
      { key: "t7", agent: "assistant", title: "Consolidar informe ejecutivo", desc: "Unir los resultados del equipo en un informe.", secs: 4, deps: ["t6"], activities: ["Reuniendo resultados del equipo", "Redactando resumen ejecutivo", "Verificando cifras"], out: out({ summary: "Informe ejecutivo consolidado.", confidence: 0.9 }) },
    ];
  }
  if (/ventas|bajaron|bajó|cayeron|caída|sales (dropped|fell)|sales are down/.test(t)) {
    return [
      { key: "b1", agent: "analyst", title: "Analizar caída de ventas por segmento", desc: "Descomponer la caída por cliente, producto y región.", secs: 6, deps: [], activities: ["Consultando datos de ventas", "Segmentando por cliente y región", "Buscando anomalías"],
        consult: { to: "sales", q: "¿Hubo cambios en el pipeline o en el equipo este mes?", a: "Perdimos 2 cuentas medianas por precio y el pipeline de nuevos leads bajó 18%." },
        out: out({ summary: "La caída (-14%) se concentra en 2 cuentas medianas y en menor flujo de leads nuevos.", findings: ["-14% vs. mes anterior", "62% de la caída viene de 2 cuentas", "Leads nuevos -18%"], hypotheses: ["Sensibilidad a precio frente a un competidor"], metrics: { variacion: "-14%", leads: "-18%" }, confidence: 0.76 }) },
      { key: "b2", agent: "sales", title: "Revisar pipeline y cuentas perdidas", desc: "Entender causas comerciales de las pérdidas.", secs: 5, deps: [], activities: ["Revisando oportunidades perdidas", "Contactando cuentas en riesgo", "Priorizando recuperación"], out: out({ summary: "Dos cuentas perdidas por precio; hay 5 oportunidades recuperables.", findings: ["5 oportunidades recuperables", "Competidor ofrece 9% menos"], recommendations: ["Plan de retención con descuento controlado"], confidence: 0.8 }) },
      { key: "b3", agent: "accounting", title: "Medir impacto financiero", desc: "Cuantificar efecto en ingresos y margen.", secs: 5, deps: ["b1"], activities: ["Calculando ingresos perdidos", "Proyectando flujo de caja"], out: out({ summary: "Impacto estimado de $38,000 en el trimestre; margen estable.", metrics: { impacto_trimestre: "$38,000" }, confidence: 0.82 }) },
      { key: "b4", agent: "assistant", title: "Consolidar informe", desc: "Unir resultados.", secs: 4, deps: ["b2", "b3"], activities: ["Reuniendo resultados", "Redactando resumen"], out: out({ summary: "Informe consolidado.", confidence: 0.88 }) },
    ];
  }
  if (/contrat|vacante|personal|reclut|\bhire\b|hiring|vacanc/.test(t)) {
    return [
      { key: "c1", agent: "hr", title: "Definir perfiles y banda salarial", desc: "Perfiles, requisitos y rango salarial de mercado.", secs: 5, deps: [], activities: ["Definiendo perfiles", "Comparando banda salarial"], out: out({ summary: "Dos perfiles senior definidos; banda $3,600-$4,200.", metrics: { banda: "$3,600-$4,200" }, confidence: 0.84 }) },
      { key: "c2", agent: "accounting", title: "Validar presupuesto de contratación", desc: "Impacto en nómina y flujo de caja.", secs: 5, deps: ["c1"], activities: ["Calculando costo cargado", "Proyectando nómina"], consult: { to: "hr", q: "¿Incluyes prestaciones en la banda salarial?", a: "Sí, el rango es bruto; el costo cargado agrega ~28%." }, out: out({ summary: "Costo cargado de $7,800/mes por las 2 personas; viable dentro del presupuesto.", metrics: { costo_mensual: "$7,800" }, confidence: 0.87 }) },
      { key: "c3", agent: "legal", title: "Revisar contratos laborales", desc: "Modelos de contrato y cumplimiento.", secs: 5, deps: ["c1"], reviewing: true, activities: ["Revisando plantilla laboral", "Verificando cumplimiento"], out: out({ summary: "Plantilla vigente cumple; agregar cláusula de confidencialidad.", confidence: 0.85 }) },
      { key: "c4", agent: "assistant", title: "Consolidar informe", desc: "Unir resultados.", secs: 4, deps: ["c2", "c3"], activities: ["Reuniendo resultados", "Redactando resumen"], out: out({ summary: "Informe consolidado.", confidence: 0.88 }) },
    ];
  }
  const failing = /error|falla|fall[óo]/.test(t);
  return [
    { key: "d1", agent: "analyst", title: "Investigar y estructurar el pedido", desc: "Entender el pedido y definir qué datos hacen falta.", secs: 5, deps: [], activities: ["Estructurando el problema", "Reuniendo datos relevantes"], out: out({ summary: "Pedido estructurado en 3 líneas de análisis.", findings: ["Se requiere validación operativa"], confidence: 0.75 }) },
    { key: "d2", agent: "operations", title: "Evaluar viabilidad operativa", desc: "Impacto operativo y recursos.", secs: 5, deps: ["d1"], fail: failing ? "El sistema de capacidad no respondió (timeout 30s)" : undefined, activities: ["Revisando carga actual", "Evaluando recursos"], out: out({ summary: "Operativamente viable con ajustes menores.", confidence: 0.8 }) },
    { key: "d3", agent: "assistant", title: "Consolidar informe", desc: "Unir resultados.", secs: 4, deps: ["d2"], activities: ["Reuniendo resultados", "Redactando resumen"], out: out({ summary: "Informe consolidado.", confidence: 0.85 }) },
  ];
}

/** B7 demo: the internal auditor's stamp of a finished request, one kind per scenario (fixed demo figures taken from
 * the scenario outputs above). The $50,000 proposal shows an inconsistency, the sales drop a verification and the
 * hiring plan "not verified"; anything else has no audit. */
export function demoRequestAudit(req: Request, tasks: Task[]): RequestAudit | null {
  const t = req.text.toLowerCase();
  const kind = /50[, ]?000|propuesta|cliente|cotiz|proposal|\bquote/.test(t) ? "p50k"
    : /ventas|bajaron|bajó|cayeron|caída|sales (dropped|fell)|sales are down/.test(t) ? "sales"
    : /contrat|vacante|personal|reclut|\bhire\b|hiring|vacanc/.test(t) ? "hire" : null;
  if (!kind) return null;
  const ref = (key: string) => tasks.find((x) => buildPlan(req.text).find((s) => s.key === key)?.title === x.title)?.id ?? key;
  const base = { task_id: `${req.id}#audit`, title: tr("mock.audit.title"), agent_id: "assistant", finished_at: nowIso() };
  const audit: TaskAudit = kind === "p50k"
    ? { ...base, status: "inconsistency", summary: tr("mock.audit.p50k.summary"), findings: [tr("mock.audit.p50k.f1"), tr("mock.audit.p50k.f2")],
      evidence: [`task:${ref("t1")}.metrics.margen_estimado=31%`, `task:${ref("t3")}.metrics.margen_real=24%`, `task:${ref("t4")}.metrics.base=24%`], compared: 2, inconsistencies: 1, confidence: 0.85 }
    : kind === "sales"
      ? { ...base, status: "verified", summary: tr("mock.audit.sales.summary"), findings: [tr("mock.audit.sales.f1"), tr("mock.audit.sales.f2")],
        evidence: [`task:${ref("b1")}.metrics.variacion=-14%`, `task:${ref("b3")}.summary=-14%`, `task:${ref("b1")}.metrics.leads=-18%`, `task:${ref("b2")}.summary=-18%`], compared: 2, inconsistencies: 0, confidence: 0.9 }
      : { ...base, status: "unverified", summary: tr("mock.audit.hire.summary"), findings: [tr("mock.audit.hire.f1")], evidence: [], compared: 0, inconsistencies: 0, confidence: 0.4 };
  return { request_id: req.id, status: audit.status, audits: [audit] };
}

const fullOutput = (o: Partial<StructuredOutput>): StructuredOutput => ({
  summary: "", findings: [], metrics: {}, hypotheses: [], evidence: [], recommendations: [], confidence: 0.8, suggested_tasks: [], ...o,
});

export class MockBackend {
  /** F1: a report with the goal its request points to */
  private withGoal(r: Report): Report { const goal = this.goals.refOf(r.request_id); return goal ? { ...r, goal } : r; }
  /** the demo's agents, read-only (the offices directory lists them) */
  agentList(): readonly Agent[] { return this.agents; }
  private listeners = new Set<(f: WsFrame) => void>();
  private gen = 0;
  private agents: Agent[] = [];
  private tasks: Task[] = [];
  private requests: Request[] = [];
  private conversations: Conversation[] = [];
  private messages: Record<string, Message[]> = {};
  private approvals: Approval[] = [];
  private reports: Report[] = [];
  /** B7: the internal auditor's stamp per request (GET /requests/{id}/audit) */
  private audits = new Map<string, RequestAudit>();
  private evidence = new Map<string, ReportEvidence>(); // B6: report id -> checked citations (demo scenario)
  private activity: ActivityItem[] = [];
  private errorsCount = 0;
  private budget = 50;
  private decisions = new Map<string, (d: "approve" | "reject") => void>();
  private counter = new Map<string, Record<string, unknown>>();
  private awaySeeded = false; // "while you were away" (B3): the overnight approval is added once per page load
  /** agent id -> active budget pause (GET /budget `pauses`) */
  private pauses = new Map<string, { scope: "agent"; scope_id: string; request_id: string; since: string; cap_usd: number; spent_usd: number; needed_usd: number; waiters: number }>();
  private specs = new Map<string, TaskSpec>();
  private running = new Map<string, number>(); // agent -> number of tasks running
  private orgCfg = new MockOrgConfig(); // workflow templates, onboarding, org settings and schedules
  private orgChart = new MockOrgChart(() => this.agents); // >>> org <<< departments, org chart, job descriptions, delegation, industries
  private customers = new MockCustomers(() => this.agents, () => this.requests); // B12: customer district (buildings, clones, scoped requests)
  private goals = new MockGoals(() => this.requests, (id) => (id === "contabilidad" ? "Contabilidad" : id)); // F1: company goals
  private perms = new MockPermissions(); // approval permissions per agent
  private art = new MockArtifacts((t, p, a) => this.emit(t, p, a), (ms) => this.wait(ms)); // workspaces: artifact.* endpoints/events
  private chat = new MockChat({
    emit: (t, p, a) => this.emit(t, p, a), wait: (ms) => this.wait(ms), agent: (id) => this.agents.find((a) => a.id === id), agents: () => this.agents,
    setState: (id, st, act, tid, pr) => this.setState(id, st, act, tid, pr), log: (a, k, t) => this.log(a, k, t),
    planPreview: (text) => buildPlan(text).map((s) => ({ key: s.key, agent: s.agent, title: s.title })),
    draftOf: (id) => this.draftOf(id), startRequest: (text, office) => this.startRequest(text, false, office), startDirectTask: (id, text, reason, office) => this.startDirectTask(id, text, reason, office), uid,
  }); // chat routing: POST /messages, chat.* and route.decided
  private hist = new MockChatHistory({
    chat: () => this.chat.all(), requestConvs: () => this.conversations, requestMessages: (id) => this.messages[id] || [], agents: () => this.agents,
    removeChat: (c) => this.chat.remove(c),
    removeRequestConv: (id) => { this.conversations = this.conversations.filter((c) => c.id !== id); delete this.messages[id]; },
    renameRequestConv: (id, title) => { const c = this.conversations.find((x) => x.id === id); if (c) c.title = title; },
  }); // chat history: enriched /conversations, /chats/*, rename/archive/delete, read markers
  private cmds = new MockCommands({ agents: () => this.agents, chatCount: (c) => this.chat.all()[c]?.length ?? 0, startRequest: (t) => this.startRequest(t) }); // slash commands
  private rewards = new MockRewards((t, p, a) => this.emit(t, p, a)); // coins + shop: earned only when a task finishes
  private roles = new MockRoles(); // role templates + hiring from a template

  private inbox = new MockInbox({ approvals: () => this.approvals, tasks: () => this.tasks }); // B17: fast approvals inbox

  /** POST /approvals/batch for a project of the projects demo (same body as the real API). */
  private async projectsBatch(body: any) {
    const { projectsMock } = await import("../projects/mock");
    return projectsMock.decideBatch(String(body?.filter?.project_id ?? ""), { action: String(body?.filter?.action ?? ""), decision: body?.decision === "approve" ? "approve" : "reject", expected_count: Number(body?.expected_count), include_high: !!body?.include_high });
  }
  // proactive suggestions (B2): one per metric signal; accepting starts a normal mock request
  private initiatives = new MockInitiatives((text) => this.startRequest(text), { signals: CONFIG_SIGNALS, fields: SIGNAL_FIELDS });
  private stalls = new MockStalls();
  private agentHist = new MockAgentHistory(); // F4: configuration history of each agent
  private positions = new MockPositions(); // positions inside a department
  private caps = new MockCapabilities(); // skills, tools and connections of the agents (kits, catalog, locks)
  private requestLib = new MockRequestLibrary(); // library of requests with blanks
  private conns = new MockConnections((t, p, a) => this.emit(t, p, a)); // connections + controls: connection.*, control.* endpoints/events
  private rituals = new MockRituals({
    agents: () => this.agents, tasks: () => this.tasks, approvals: () => this.approvals,
    emit: (t, p, a) => this.emit(t, p, a), note: (text) => this.chat.note("system", "user", "chat", text),
  }); // B4: daily stand-up and weekly retro (/rituals/*, ritual.held)
  private shield = new MockShield((t, p, a) => this.emit(t, p, a), () => this.agents, ORG); // B10: security.alert demo, /audit security log, traces
  private rehearsal = new MockRehearsal((t, p, a) => this.emit(t, p, a)); // B9: rehearsal switches, would-have-done log, verdicts
  private helpers = new MockHelpers({
    emit: (t, p, a) => this.emit(t, p, a), wait: (ms) => this.wait(ms), uid, nowIso, assistantId: () => this.agents.find((a) => a.role === "assistant")?.id ?? "assistant",
    addTask: (t) => { this.tasks.push(t); }, emitTask: (type, t) => this.emitTask(type, t),
    deliver: (g) => this.deliverHelpers(g),
  }); // temporary helpers: helpers.* events, /requests/{id}/helpers
  private debates = new MockDebates({ emit: (t, p, a) => this.emit(t, p, a), wait: (ms) => this.wait(ms), agents: () => this.agents }); // B5 team debates
  /** request id -> the person asked for a debate ([[debate]]) or the request is a decision between alternatives */
  private debateWanted = new Map<string, ReturnType<typeof MockDebates.wants>>();

  constructor() { this.seed(); }

  private seed() {
    this.agents = SEED_AGENTS.map((a) => ({ ...a, metrics: { ...a.metrics }, state: "idle" as AgentState, activity: "Disponible", current_task_id: null, progress: 0 }));
    this.tasks = []; this.requests = []; this.conversations = []; this.messages = {}; this.approvals = [];
    this.reports = []; this.audits.clear(); this.evidence?.clear(); this.activity = []; this.errorsCount = 0; this.chat?.reset(); this.hist?.reset(); this.decisions.clear(); this.counter.clear(); this.specs.clear(); this.running.clear();
    this.helpers?.reset(); this.debates?.reset(); this.debateWanted?.clear(); this.agentHist?.reset(); this.positions?.reset(); this.requestLib?.reset();
    this.seedDeptApproval();
  }

  /** D2 demo: Contabilidad's agent proposes a new document in its department's Drive (an fs write held for approval,
   * with the path in `context` as the backend sends it), so the department screen shows "Para revisar" and "Propuesto". */
  private seedDeptApproval() {
    const path = "/Offices/Contabilidad/Bancos y conciliaciones/conciliacion-octubre.md";
    const ap: Approval = {
      id: "appr_dept_demo", task_id: "task_dept_demo", agent_id: "accounting", action: "fs.write_document",
      title: "Guardar la conciliación bancaria de octubre",
      details: "Documento nuevo en Bancos y conciliaciones: conciliacion-octubre.md. Saldo BAC conciliado con el extracto; quedan 2 movimientos por identificar.",
      risk: "low", status: "pending", created_at: new Date(Date.now() - 25 * 60_000).toISOString(), resolved_at: null, required_approvals: 1,
      context: { path, action: "write_document" },
    };
    this.approvals.unshift(ap);
    this.decisions.set(ap.id, (d) => {
      ap.status = d === "approve" ? "approved" : "rejected"; ap.resolved_at = nowIso();
      this.emit("approval.resolved", { approval: { ...ap } }, ap.agent_id);
      this.log(ap.agent_id, "approval.resolved", `${ap.title}: ${d === "approve" ? "aprobada" : "rechazada"}`);
      this.pushMetrics();
    });
  }

  // ---- realtime -----------------------------------------------------------------------------
  connect(cb: (f: WsFrame) => void) {
    this.listeners.add(cb);
    cb(this.frame("hello", { agents: this.agents }));
    return () => { this.listeners.delete(cb); };
  }
  private frame(type: string, payload: unknown, agent_id?: string): WsFrame {
    return { id: uid("evt"), type, ts: nowIso(), org_id: ORG, ...(agent_id ? { agent_id } : {}), payload };
  }
  /** GET /away-summary, POST /away-summary/heartbeat|dismiss (B3): a simulated night, see away-mock.ts. */
  private awaySummary(method: string, sub: string | undefined, q: URLSearchParams) {
    if (method === "POST") {
      if (sub === "dismiss") mockAwayDismiss();
      return { last_seen_at: nowIso(), visit_started_at: nowIso() };
    }
    if (!this.awaySeeded && this.agents.length) {
      this.awaySeeded = true;
      const agent = this.agents.find((x) => x.id !== "assistant") ?? this.agents[0];
      const ap = overnightApproval(agent.id, uid("appr"), new Date(Date.now() - 3 * 3600_000).toISOString());
      this.approvals.unshift(ap);
      this.emit("approval.requested", { approval: { ...ap } }, agent.id);
      this.decisions.set(ap.id, (d) => {
        ap.status = d === "approve" ? "approved" : "rejected"; ap.resolved_at = nowIso();
        this.emit("approval.resolved", { approval: { ...ap } }, agent.id);
        this.log(agent.id, "approval.resolved", `${ap.title}: ${d === "approve" ? "aprobada" : "rechazada"}`);
        this.pushMetrics();
      });
      this.pushMetrics();
    }
    const h = q.get("min_hours");
    return mockAway(this.agents, this.approvals, h === null ? undefined : Number(h));
  }

  /** Requests cancelled by the person: what their still-running simulated flow would report is dropped. */
  private cancelledReqs = new Set<string>();
  private emit(type: string, payload: unknown, agent_id?: string) {
    const p = payload as { request_id?: string; task?: { request_id?: string } } | null;
    const rid = p?.request_id ?? p?.task?.request_id;
    if (rid && this.cancelledReqs.has(rid) && (type === "request.completed" || type === "report.created" || type === "task.completed" || type === "task.started")) return;
    const f = this.frame(type, payload, agent_id);
    this.listeners.forEach((l) => l(f));
  }
  private wait(ms: number) {
    const g = this.gen;
    return new Promise<void>((res, rej) => setTimeout(() => (g === this.gen ? res() : rej(new Cancelled())), ms));
  }
  private agent(id: string) { return this.agents.find((a) => a.id === id)!; }
  /** POST /requests/{id}/cancel: its open approvals are rejected, its open tasks stop and the request ends as cancelled. */
  private cancelRequest(id: string) {
    const req = this.requests.find((r) => r.id === id);
    if (!req) throw new Error(`POST /requests/${id}/cancel -> 404`);
    if (req.status === "cancelled") return { request_id: id, status: "cancelled", already: true, stopped_tasks: 0, running_tasks: 0, cancelled_approvals: 0, cancelled_holds: 0, cancelled_questions: 0 };
    if (req.status === "done" || req.status === "failed") throw new Error(`POST /requests/${id}/cancel -> 409`);
    this.cancelledReqs.add(id);
    const mine = this.tasks.filter((t) => t.request_id === id);
    const ids = new Set(mine.map((t) => t.id));
    let approvals = 0;
    for (const ap of this.approvals.filter((a) => a.status === "pending" && ids.has(a.task_id))) {
      const decide = this.decisions.get(ap.id);
      if (decide) decide("reject"); else { ap.status = "rejected"; ap.resolved_at = nowIso(); this.emit("approval.resolved", { approval: { ...ap } }, ap.agent_id); }
      approvals++;
    }
    let stopped = 0, running = 0;
    for (const t of mine) {
      if (!["pending", "running", "awaiting_approval", "needs_input", "blocked"].includes(t.status) || t.status === "blocked") continue;
      stopped++;
      if (t.status !== "pending") running++;
      t.status = "blocked";
      this.emitTask("task.blocked", t);
      this.setState(t.agent_id, "idle", "Disponible", null, 0);
    }
    req.status = "cancelled";
    this.emit("request.status_changed", { request_id: id, status: "cancelled" });
    this.pushMetrics();
    return { request_id: id, status: "cancelled", stopped_tasks: stopped, running_tasks: running, cancelled_approvals: approvals, cancelled_holds: 0, cancelled_questions: 0 };
  }
  /** GET /needs-you(/count): the demo acts as its owner (needsyou-mock.ts). */
  private async needsYou(countOnly: boolean) {
    const inbox = (await this.inbox.handle("GET", ["approvals", "inbox"], undefined, async () => null)) as { items: Parameters<typeof mockNeedsYou>[0] };
    const sugg = (await this.initiatives.handle("GET", ["initiatives"], new URLSearchParams("status=pending"))) as Parameters<typeof mockNeedsYou>[1];
    return mockNeedsYou(inbox.items, sugg, (id) => this.agents.find((a) => a.id === id)?.name ?? id, Date.now(), countOnly);
  }

  private setState(id: string, state: AgentState, activity: string, task_id: string | null, progress: number) {
    const a = this.agent(id);
    if (!a) return;
    Object.assign(a, { state, activity, current_task_id: task_id, progress: Math.round(progress) });
    this.emit("agent.state_changed", { agent_id: id, state, activity, task_id, progress: Math.round(progress) }, id);
  }
  private log(agent_id: string | null, kind: string, text: string) {
    const item: ActivityItem = { id: uid("act"), ts: nowIso(), agent_id, kind, text };
    this.activity.unshift(item);
    this.emit("activity.logged", { item }, agent_id ?? undefined);
  }
  private metrics(): Metrics {
    return {
      tasks_active: this.tasks.filter((t) => t.status === "running" || t.status === "awaiting_approval").length,
      tasks_done: this.tasks.filter((t) => t.status === "done").length,
      approvals_pending: this.approvals.filter((a) => a.status === "pending").length,
      cost_usd: +this.agents.reduce((s, a) => s + a.metrics.cost_usd, 0).toFixed(4),
      budget_usd: this.budget, errors: this.errorsCount, requests_total: this.requests.length,
    };
  }
  /** GET /budget: per-agent caps (demo value) with the real spend of the mock, plus the active pauses. */
  private budgetStatus() {
    const cap = 0.6;
    return {
      org: { budget_usd: this.budget, used_usd: this.agents.reduce((n, a) => n + a.metrics.cost_usd, 0), reserved_usd: 0 },
      defaults: { request_cap_usd: 5, agent_cap_usd: cap, confirm_threshold_usd: 2, period_start: nowIso() },
      agents: this.agents.map((a) => {
        const p = this.pauses.get(a.id);
        return { agent_id: a.id, cap_usd: cap, spent_usd: p ? p.spent_usd : Math.min(cap, a.metrics.cost_usd), reserved_usd: 0, paused: !!p };
      }),
      pauses: Array.from(this.pauses.values()),
    };
  }

  /** Demo of a budget cap: the agent stops (budget.exceeded), waits ~16 s as if a human raised the cap, then resumes (budget.resumed). */
  private async budgetPause(task: Task, req: Request, pct: number) {
    const id = task.agent_id;
    const cap = 0.6, spent = 0.57, needed = 0.08;
    this.pauses.set(id, { scope: "agent", scope_id: id, request_id: req.id, since: nowIso(), cap_usd: cap, spent_usd: spent, needed_usd: needed, waiters: 1 });
    const msg = "Pausado: tope de presupuesto del agente";
    this.emit("budget.exceeded", { scope: "agent", scope_id: id, request_id: req.id, agent_id: id, task_id: task.id, cap_usd: cap, spent_usd: spent, reserved_usd: 0, needed_usd: needed, resumable: true, message: msg }, id);
    this.setState(id, "blocked", msg, task.id, pct);
    this.log(id, "budget.exceeded", msg);
    await this.wait(16000);
    this.pauses.delete(id);
    this.emit("budget.resumed", { scope: "agent", scope_id: id, request_id: req.id, agent_id: id, cap_usd: cap * 2 }, id);
    this.log(id, "budget.resumed", "Presupuesto ampliado: la tarea continúa");
  }

  private pushMetrics() {
    for (const a of this.agents) a.metrics.tasks_pending = this.tasks.filter((t) => t.agent_id === a.id && (t.status === "pending" || t.status === "running")).length;
    this.emit("metrics.updated", { metrics: this.metrics() });
  }
  private sendMessage(conv: Conversation, from: string, to: string, kind: MessageKind, text: string, task_id: string | null = null) {
    const m: Message = { id: uid("msg"), conversation_id: conv.id, from, to, kind, text, task_id, ts: nowIso() };
    (this.messages[conv.id] ||= []).push(m);
    conv.last_message_at = m.ts;
    this.emit("message.sent", { message: m }, from !== "user" && from !== "system" ? from : undefined);
    return m;
  }
  private emitTask(type: string, t: Task) { this.emit(type, { task: { ...t }, ...(type === "task.created" && t.assigned_reason ? { assigned_reason: t.assigned_reason } : {}) }, t.agent_id); this.art.onTask(type, t); }

  // ---- orchestrator -------------------------------------------------------------------------
  private async startRequest(raw: string, rehearsal = false, office?: string): Promise<string> {
    const want = MockDebates.wants(raw);
    const text = MockDebates.strip(raw); // the [[debate]] marker is an instruction to the backend, not part of the request
    const req: Request = { id: uid("req"), text, status: "planning", created_at: nowIso(), report_id: null, cost_usd: 0, ...(office ? { office_id: office } : {}) };
    if (want.marked || want.decision) this.debateWanted.set(req.id, want);
    this.requests.unshift(req);
    if (rehearsal) this.rehearsal.markRequest(req.id); // B9: nothing this request would send is sent
    this.emit("request.received", { request_id: req.id, text, ...(office ? { office_id: office } : {}), ...(rehearsal ? { rehearsal: true } : {}) });
    // demo of the model-key failure notice: "[[clave propia]]" / "[[clave plataforma]]" in a request raises provider.auth_failed
    const authDemo = /\[\[clave (propia|plataforma)\]\]/i.exec(raw);
    if (authDemo) this.emit("provider.auth_failed", { key_source: authDemo[1].toLowerCase() === "propia" ? "own" : "platform" });
    this.art.onRequest(text);
    this.log("assistant", "request.received", `Nuevo pedido: ${text}`);
    const conv: Conversation = { id: uid("conv"), title: text.slice(0, 80), participants: ["assistant"], request_id: req.id, last_message_at: nowIso() };
    this.conversations.unshift(conv);
    this.messages[conv.id] = [];
    this.sendMessage(conv, "user", "assistant", "chat", text);
    this.pushMetrics();
    const plan = () => { this.orchestrate(req, conv).catch(() => { /* cancelled by reset */ }); };
    // temporary helpers: a list of 4+ things or several attachments is offered as a split; the plan waits for the answer
    const owner = buildPlan(text).find((s) => s.agent !== "assistant")?.agent ?? "assistant";
    if (!this.helpers.propose(req, owner, plan)) plan();
    return req.id;
  }

  /** The draft the last finished task of an agent left on its desk (see syncDesks in lib/drive.ts). */
  private draftOf(agentId: string): FileRef | undefined {
    const t = [...this.tasks].reverse().find((x) => x.agent_id === agentId && x.status === "done");
    return t ? draftRef(agentId, t.title) : undefined;
  }

  /** Task asked in an agent's own 1:1 chat: only that agent works on it. Resolves with the summary. */
  private async startDirectTask(agentId: string, text: string, reason?: string, office?: string): Promise<string> {
    const title = tr("mock.direct.title", { text: text.slice(0, 48) });
    const req: Request = { id: uid("req"), text, status: "running", created_at: nowIso(), report_id: null, cost_usd: 0, ...(office ? { office_id: office } : {}) };
    this.requests.unshift(req);
    this.emit("request.received", { request_id: req.id, text, ...(office ? { office_id: office } : {}) });
    const spec: TaskSpec = {
      key: "direct", agent: agentId, title, desc: tr("mock.direct.desc"), secs: 4, deps: [],
      activities: [tr("mock.direct.act1"), tr("mock.direct.act2"), tr("mock.direct.act3")],
      out: out({ summary: tr("mock.direct.summary", { title }), confidence: 0.82 }),
    };
    const task: Task = {
      id: uid("task"), request_id: req.id, workflow_id: null, title, description: spec.desc, agent_id: agentId, status: "pending",
      depends_on: [], parent_task_id: null, created_at: nowIso(), started_at: null, finished_at: null, output: null,
      assigned_reason: reason || tr("mock.reason.direct"),
      ...(office ? { office_id: office } : {}),
    };
    this.specs.set(task.id, spec); this.tasks.push(task);
    this.emit("plan.created", { request_id: req.id, tasks: [{ id: task.id, title, agent_id: agentId, depends_on: [] }] }, agentId);
    this.emitTask("task.created", task);
    this.pushMetrics();
    await this.runTask(task, req);
    req.status = task.status === "done" ? "done" : "failed";
    if (task.status === "done") this.emit("request.completed", { request_id: req.id, report_id: null }, agentId);
    this.pushMetrics();
    return task.output?.summary || "";
  }

  private async orchestrate(req: Request, conv: Conversation) {
    this.setState("assistant", "thinking", "Analizando el pedido", null, 15);
    await this.wait(900);
    this.setState("assistant", "thinking", "Planificando tareas y dependencias", null, 60);
    // demo: a planning meeting (project draft planned phase by phase while the team meets in the meeting room)
    const meetingDemo = /reuni[oó]n de planificaci[oó]n|planning meeting/i.test(req.text);
    if (meetingDemo) {
      const { projectsMock } = await import("../projects/mock");
      await projectsMock.createDraft({ goal: req.text, template_id: "tpl-generic" });
      await this.wait(34000); // long enough for the team to walk to the meeting room and for the phases to appear
    } else await this.wait(1500);
    const specs = buildPlan(req.text);
    // demo: an agent hits its budget cap mid-task and waits for the cap to be raised
    if (/tope de presupuesto|budget (cap|pause)/i.test(req.text) && specs.length > 1) specs[1].budgetPause = true;
    const keyToId = new Map<string, string>();
    const tasks: Task[] = specs.map((s) => {
      const t: Task = {
        id: uid("task"), request_id: req.id, workflow_id: null, title: s.title, description: s.desc, agent_id: s.agent, status: "pending",
        depends_on: [], parent_task_id: null, created_at: nowIso(), started_at: null, finished_at: null, output: null,
        assigned_reason: tr(`mock.reason.${s.key}`),
        ...(req.office_id ? { office_id: req.office_id } : {}),
      };
      keyToId.set(s.key, t.id); this.specs.set(t.id, s);
      return t;
    });
    tasks.forEach((t, i) => { t.depends_on = specs[i].deps.map((k) => keyToId.get(k)!); });
    this.tasks.push(...tasks);
    const plan: PlanTask[] = tasks.map((t) => ({ id: t.id, title: t.title, agent_id: t.agent_id, depends_on: t.depends_on }));
    this.emit("plan.created", { request_id: req.id, tasks: plan }, "assistant");
    this.log("assistant", "plan.created", `Plan creado con ${tasks.length} tareas`);
    for (const t of tasks) this.emitTask("task.created", t);
    conv.participants = Array.from(new Set(["assistant", ...tasks.map((t) => t.agent_id)]));
    this.setState("assistant", "talking", "Delegando tareas al equipo", null, 80);
    // delegation messages (assistant -> each agent), draws lines in the office
    const delegated = Array.from(new Set(tasks.filter((t) => t.depends_on.length === 0 || true).map((t) => t.agent_id))).filter((a) => a !== "assistant");
    for (const a of delegated) {
      const first = tasks.find((t) => t.agent_id === a)!;
      this.sendMessage(conv, "assistant", a, "delegation", `Te asigno: ${first.title}.`, first.id);
      await this.wait(450);
    }
    this.setState("assistant", "waiting", "Coordinando al equipo", null, 0);
    this.pushMetrics();

    // B5: one advisory debate before the decision (the last task that is not the assistant's), like the backend
    const want = this.debateWanted.get(req.id);
    if (want) {
      this.debateWanted.delete(req.id);
      const decider = [...tasks].reverse().find((t) => t.agent_id !== "assistant") ?? tasks[tasks.length - 1];
      const ids = want.ids.length ? want.ids : Array.from(new Set([decider.agent_id, ...tasks.map((t) => t.agent_id)])).filter((a) => a !== "assistant");
      this.setState("assistant", "working", "Moderando el debate del equipo", null, 32);
      const d = await this.debates.run({ topic: decider.title, agentIds: ids, trigger: want.marked ? "user_request" : "planner_decision", requestId: req.id, taskId: decider.id });
      this.sendMessage(conv, "assistant", "user", "chat", MockDebates.chatLine(d));
      this.setState("assistant", "waiting", "Coordinando al equipo", null, 0);
    }

    // scheduler: run tasks whose dependencies are done, in parallel
    const started = new Set<string>();
    const pending = new Set(tasks.map((t) => t.id));
    while (pending.size) {
      let progressed = false;
      for (const id of Array.from(pending)) {
        const t = this.tasks.find((x) => x.id === id)!;
        const deps = t.depends_on.map((d) => this.tasks.find((x) => x.id === d)!);
        if (deps.some((d) => d.status === "failed" || d.status === "blocked")) { pending.delete(id); continue; }
        if (deps.every((d) => d.status === "done") && !started.has(id)) {
          started.add(id); pending.delete(id); progressed = true;
          this.runTask(t, req).catch(() => { /* cancelled */ });
        }
      }
      if (!pending.size) break;
      await this.wait(progressed ? 200 : 400);
    }
    // wait for all tasks in this request to reach a terminal state
    while (tasks.some((t) => !["done", "failed", "blocked"].includes(this.tasks.find((x) => x.id === t.id)!.status))) await this.wait(400);
    const all = tasks.map((t) => this.tasks.find((x) => x.id === t.id)!);
    if (all.every((t) => t.status === "done")) await this.finishRequest(req, all);
    else {
      this.log("assistant", "request.failed", "El pedido no pudo completarse: hay tareas bloqueadas o fallidas");
      this.setState("assistant", "idle", "Disponible", null, 0);
    }
    this.pushMetrics();
  }

  /** The helpers group is over: the responsible joins what the parts left into one report, says it in the conversation with
   * its file, and the conversation gets the folded block of the group. What did not finish is said by name. */
  private deliverHelpers(g: HelperGroup) {
    const req = this.requests.find((x) => x.id === g.request_id);
    if (!req) return;
    const owner = g.owner_agent_id;
    const done = g.parts.filter((p) => p.status === "done");
    const missing = g.parts.filter((p) => p.status !== "done").map((p) => p.label);
    const cost = Math.round(g.spent_usd * 100) / 100;
    const report: Report = {
      id: uid("rep"), request_id: req.id, title: `Informe: ${req.text.slice(0, 70)}`,
      summary: tr("helpers.result.summary", { done: done.length, total: g.parts.length }),
      sections: done.map((p) => ({ heading: p.label, body: this.tasks.find((x) => x.id === p.task_id)?.output?.summary ?? "" })),
      contributors: [owner], cost_usd: cost, created_at: nowIso(),
    };
    this.reports.unshift(report);
    this.emit("report.created", { report }, owner);
    req.report_id = report.id; req.status = "done"; req.cost_usd = cost;
    this.emit("request.completed", { request_id: req.id, report_id: report.id }, owner);
    this.log(owner, "request.completed", `Pedido completado. Informe: ${report.title}`);
    const said = tr("helpers.result.msg", { done: done.length, total: g.parts.length });
    const gap = missing.length ? " " + tr(g.status === "stopped" ? "helpers.result.stopped" : "helpers.result.missing", { missing: missing.join(", ") }) : "";
    this.chat.note(owner, "user", "chat", said + gap, [draftRef(owner, report.title)]);
    this.chat.note(owner, "user", "answer", "", undefined, g.id);
    this.pushMetrics();
  }

  private async finishRequest(req: Request, tasks: Task[]) {
    this.setState("assistant", "working", "Sintetizando informe final", null, 50);
    await this.wait(1800);
    const body = (t: Task) => [t.output?.summary, ...(t.output?.findings || []).map((f) => `• ${f}`)].filter(Boolean).join("\n");
    const contributors = Array.from(new Set(tasks.map((t) => t.agent_id)));
    const cost = +this.agents.reduce((s, a) => s + a.metrics.cost_usd, 0).toFixed(2);
    const is50k = /50[, ]?000|propuesta/i.test(req.text);
    const report: Report = {
      id: uid("rep"), request_id: req.id, title: `Informe: ${req.text.slice(0, 70)}`,
      summary: is50k
        ? "La propuesta de $50,000 es viable pero el margen real baja de 31% a 24% por el costo de capacidad adicional, y requiere contratar 2 personas (3-4 semanas). Contrato aceptable con ajustes. La propuesta fue enviada tras tu aprobación."
        : tasks.map((t) => t.output?.summary).filter(Boolean).join(" "),
      sections: tasks.filter((t) => t.agent_id !== "assistant").map((t) => ({ heading: `${this.agent(t.agent_id).title}: ${t.title}`, body: body(t) })),
      contributors, cost_usd: cost, created_at: nowIso(),
    };
    const audit = demoRequestAudit(req, tasks);
    if (audit) this.audits.set(req.id, audit);
    this.reports.unshift(report);
    if (is50k) this.evidence.set(report.id, demoEvidence(report, tasks, (id) => this.specs.get(id)?.key));
    this.emit("report.created", { report }, "assistant");
    req.report_id = report.id; req.status = "done"; req.cost_usd = cost;
    this.emit("request.completed", { request_id: req.id, report_id: report.id }, "assistant");
    this.log("assistant", "request.completed", `Pedido completado. Informe: ${report.title}`);
    this.chat.note("assistant", "user", "chat", tr("mock.task.done", { title: report.title }));
    this.setState("assistant", "completed", "Informe entregado", null, 100);
    await this.wait(2500);
    if (this.agent("assistant").state === "completed") this.setState("assistant", "idle", "Disponible", null, 0);
  }

  private bump(id: string, d: number) { this.running.set(id, (this.running.get(id) || 0) + d); }
  private settle(id: string, delay: number) {
    this.wait(delay).then(() => {
      const a = this.agent(id);
      if ((this.running.get(id) || 0) === 0 && a.state === "completed") this.setState(id, "idle", "Disponible", null, 0);
    }).catch(() => {});
  }

  private async runTask(task: Task, req: Request) {
    const spec = this.specs.get(task.id)!;
    const id = task.agent_id;
    const t0 = Date.now();
    task.status = "running"; task.started_at = nowIso();
    this.bump(id, 1);
    this.emitTask("task.started", task);
    this.log(id, "task.started", tr("mock.act.started", { name: this.agent(id).name.split(" ")[0], task: task.title, reason: task.assigned_reason || "" }));
    this.setState(id, "thinking", "Entendiendo la tarea", task.id, 5);
    this.pushMetrics();
    await this.wait(800);

    const steps = Math.max(6, Math.round((spec.secs * 1000) / 500));
    let consulted = !spec.consult;
    try {
      for (let i = 1; i <= steps; i++) {
        const pct = Math.min(94, (i / steps) * 94);
        const phase = Math.min(spec.activities.length - 1, Math.floor((i / steps) * spec.activities.length));
        const reviewing = spec.reviewing && i > steps * 0.55;
        this.setState(id, reviewing ? "reviewing" : "working", reviewing ? `Revisando: ${spec.activities[phase]}` : spec.activities[phase], task.id, pct);
        if (spec.budgetPause && i === Math.ceil(steps * 0.5)) await this.budgetPause(task, req, pct);
        if (!consulted && i >= steps * 0.4) {
          consulted = true;
          await this.doConsult(task, spec, id);
        }
        await this.wait(500);
      }
    } catch (e) { if (e instanceof Cancelled) return; throw e; }

    if (spec.fail) {
      task.status = "failed"; task.finished_at = nowIso(); this.bump(id, -1); this.errorsCount++;
      this.emit("error", { agent_id: id, message: spec.fail }, id);
      this.emitTask("task.failed", task);
      this.setState(id, "error", spec.fail, task.id, 60);
      this.log(id, "task.failed", `${task.title} falló: ${spec.fail}`);
      this.pushMetrics();
      await this.wait(6000);
      if (this.agent(id).state === "error") this.setState(id, "idle", "Disponible", null, 0);
      return;
    }

    const rehearsing = spec.approval ? this.rehearsal.rehearsing(id, task.request_id) : "";
    if (spec.approval && rehearsing) {
      // B9: in a rehearsal the action is recorded as "would have done" and not executed; no approval is asked.
      this.rehearsal.record(rehearsing, task.request_id, task.id, id, spec.approval);
      this.log(id, "tool.rehearsed", tr("mock.act.rehearsed", { title: spec.approval.title }));
    }
    if (spec.approval && !rehearsing) {
      const ap: Approval = {
        id: uid("appr"), task_id: task.id, agent_id: id, action: spec.approval.action, title: spec.approval.title,
        details: spec.approval.details, risk: spec.approval.risk, status: "pending", created_at: nowIso(), resolved_at: null,
        ...(req.office_id ? { office_id: req.office_id } : {}),
      };
      this.approvals.unshift(ap);
      task.status = "awaiting_approval";
      this.setState(id, "awaiting_approval", `Esperando aprobación: ${spec.approval.title}`, task.id, 100);
      this.emitTask("task.started", task); // status carries awaiting_approval; the spec has no dedicated event
      this.emit("approval.requested", { approval: { ...ap } }, id);
      this.log(id, "approval.requested", `Aprobación requerida: ${ap.title}`);
      this.chat.note("assistant", "user", "chat", tr("mock.task.approval", { title: ap.title }));
      this.pushMetrics();
      const decision = await new Promise<"approve" | "reject">((res) => this.decisions.set(ap.id, res));
      ap.status = decision === "approve" ? "approved" : "rejected"; ap.resolved_at = nowIso();
      this.emit("approval.resolved", { approval: { ...ap } }, id);
      this.log(id, "approval.resolved", `${ap.title}: ${decision === "approve" ? "aprobada" : "rechazada"}`);
      if (decision === "reject") {
        task.status = "blocked";
        this.bump(id, -1);
        this.emitTask("task.blocked", task);
        this.setState(id, "blocked", "Aprobación rechazada: tarea bloqueada", task.id, 100);
        this.pushMetrics();
        await this.wait(6000);
        if (this.agent(id).state === "blocked") this.setState(id, "idle", "Disponible", null, 0);
        return;
      }
      task.status = "running";
      this.setState(id, "working", "Enviando propuesta al cliente", task.id, 96);
      await this.wait(1400);
    }

    // finish
    const cost = +(0.03 + Math.random() * 0.09).toFixed(4);
    task.output = fullOutput(spec.out);
    if (rehearsing && spec.approval) task.output = { ...task.output, summary: tr("mock.task.rehearsed", { title: spec.approval.title }), evidence: [...task.output.evidence, tr("mock.act.rehearsed", { title: spec.approval.title })] };
    task.status = "done"; task.finished_at = nowIso();
    this.bump(id, -1);
    const a = this.agent(id);
    const dur = (Date.now() - t0) / 1000;
    a.metrics.tasks_completed++;
    a.metrics.avg_seconds = Math.round(((a.metrics.avg_seconds * (a.metrics.tasks_completed - 1)) + dur) / a.metrics.tasks_completed);
    a.metrics.cost_usd = +(a.metrics.cost_usd + cost).toFixed(4);
    req.cost_usd = +(req.cost_usd + cost).toFixed(4);
    // F2: like the simulated runtime against the real backend, the agent saves its draft on its desk
    this.emit("file.activity", { agent_id: id, task_id: task.id, action: "write", path: draftRef(id, task.title).path }, id);
    this.emitTask("task.completed", task);
    this.rewards.onTaskDone({ id: task.id, title: task.title, agent_id: id });
    this.setState(id, "completed", "Tarea completada", task.id, 100);
    this.log(id, "task.completed", tr("mock.act.completed", { name: a.name.split(" ")[0], task: task.title }));
    if (id !== "assistant" && spec.key !== "direct") this.chat.note(id, "user", "chat", tr("mock.task.agentDone", { task: task.title }), [draftRef(id, task.title)]);
    this.pushMetrics();
    this.settle(id, 3200);
  }

  private async doConsult(task: Task, spec: TaskSpec, from: string) {
    const c = spec.consult!;
    const to = c.to;
    const prevTo = { ...this.agent(to) };
    const toBusy = prevTo.state === "talking";
    // like the backend: a consultation is part of the pedido's one conversation, not a conversation of its own
    let conv = this.conversations.find((c) => c.request_id === task.request_id);
    if (!conv) {
      conv = { id: uid("conv"), title: `Consulta: ${this.agent(from).name.split(" ")[0]} → ${this.agent(to).name.split(" ")[0]}`,
        participants: [from, to], request_id: task.request_id, last_message_at: nowIso() };
      this.conversations.unshift(conv);
      this.messages[conv.id] = [];
    }
    for (const p of [from, to]) if (!conv.participants.includes(p)) conv.participants.push(p);
    this.setState(from, "talking", `Consultando a ${this.agent(to).name}`, task.id, this.agent(from).progress);
    this.sendMessage(conv, from, to, "consult", c.q, task.id);
    this.log(from, "message.sent", tr("mock.act.consult", { from: this.agent(from).name.split(" ")[0], to: this.agent(to).name.split(" ")[0], q: c.q }));
    this.chat.note(from, to, "consult", c.q);
    if (!toBusy) this.setState(to, "talking", `Atendiendo consulta de ${this.agent(from).name}`, prevTo.current_task_id, prevTo.progress);
    await this.wait(5200); // time for the asker to walk to the other desk
    this.sendMessage(conv, to, from, "answer", c.a, task.id);
    this.log(to, "message.sent", tr("mock.act.answered", { from: this.agent(from).name.split(" ")[0], to: this.agent(to).name.split(" ")[0] }));
    this.chat.note(to, from, "answer", c.a);
    await this.wait(3500);
    if (!toBusy) this.setState(to, prevTo.state === "talking" ? "idle" : prevTo.state, prevTo.activity, prevTo.current_task_id, prevTo.progress);
    this.setState(from, "working", spec.activities[spec.activities.length - 1], task.id, this.agent(from).progress);
  }

  // ---- REST ---------------------------------------------------------------------------------
  async handle(method: string, rawPath: string, body?: any): Promise<unknown> {
    await new Promise((r) => setTimeout(r, 40)); // latency
    const [path, qs] = rawPath.split("?");
    const q = new URLSearchParams(qs || "");
    const seg = path.split("/").filter(Boolean);
    const [r0, r1, r2] = seg;
    if (this.roles.matches(method, seg)) {
      if (method === "GET") return this.roles.list(q);
      const res = this.roles.hire(body, this.agents);
      this.emit("hello", { agents: this.agents, helpers_enabled: true, helper_groups: this.helpers.all() });
      return res;
    }
    if (this.cmds.matches(seg)) return this.cmds.handle(method, seg, q, body);
    if (this.rituals.matches(seg)) return this.rituals.handle(method, seg, body, q);
    if (this.caps.matches(seg)) return this.caps.handle(method, seg, body, q, this.agents, (id) => mockOfficeWorld.baseOf(id));
    if (this.positions.matches(seg)) return this.positions.handle(method, seg, method === "DELETE" ? Object.fromEntries(q) : body, this.agents);
    if (this.requestLib.matches(seg)) return this.requestLib.handle(method, seg, body, q);
    if (this.agentHist.matches(seg)) return this.agentHist.handle(method, seg, this.agents, (id, lvl) => {
      const ag = this.agents.find((x) => x.id === id);
      if (ag && ag.autonomy !== lvl) { const from = ag.autonomy; ag.autonomy = lvl as typeof ag.autonomy; this.emit("agent.autonomy_changed", { agent_id: id, from, to: lvl, source: "restore" }, id); }
    });
    if (this.perms.matches(seg)) return this.perms.handle(method, seg, body, this.agents, (id, lvl) => {
      const ag = this.agents.find((x) => x.id === id);
      if (ag && ag.autonomy !== lvl) { const from = ag.autonomy; ag.autonomy = lvl; this.emit("agent.autonomy_changed", { agent_id: id, from, to: lvl, source: "permissions.manual" }, id); }
    });

    if (this.inbox.matches(method, seg)) return this.inbox.handle(method, seg, body, () => this.projectsBatch(body));
    if (this.helpers.matches(seg)) return this.helpers.handle(method, seg, body);
    if (this.debates.matches(seg)) return this.debates.handle(method, seg, q, body);
    if (this.hist.matches(method, seg, q)) return this.hist.handle(method, seg, q, body);
    if (this.rewards.matches(seg)) return this.rewards.handle(method, seg, q, body);
    if (this.initiatives.matches(seg)) return this.initiatives.handle(method, seg, q, body);
    if (this.stalls.matches(seg)) return this.stalls.handle(method, seg, body);
    if (this.art.matches(r0)) return this.art.handle(method, seg, q, body);
    // org/controls belongs to the connections mock (kill switch, viewer role). The org chart and org config mocks match
    // every other org/* path, so it is routed first or the Connections screen never learns who the viewer is.
    if (r0 === "org" && seg[1] === "controls") return this.conns.handle(method, seg, q, body);
    // >>> org
    if (this.orgChart.matches(seg)) return this.orgChart.handle(method, seg, body, q);
    if (this.customers.matches(seg)) return this.customers.handle(method, seg, q, body);
    if (this.goals.matches(seg)) return this.goals.handle(method, seg, q, body);
    // <<< org
    if (this.orgCfg.matches(seg)) return this.orgCfg.handle(method, seg, body, (text) => this.handle("POST", "/requests", { text }));
    if (this.shield.matches(method, seg)) return this.shield.handle(method, seg, q);
    if (this.rehearsal.matches(method, seg)) return this.rehearsal.handle(method, seg, q, body);
    if (this.conns.matches(r0, r2)) return this.conns.handle(method, seg, q, body);
    if (r0 === "away-summary") return this.awaySummary(method, r1, q);
    if (r0 === "needs-you" && method === "GET") return this.needsYou(r1 === "count");
    if (method === "GET") {
      if (r0 === "agents" && !r1) return this.agents;
      if (r0 === "agents" && r1 && r2 === "detail") {
        const agent = this.agent(r1);
        return {
          agent,
          tasks: this.tasks.filter((t) => t.agent_id === r1).slice().reverse().slice(0, 20),
          conversations: this.conversations.filter((c) => c.participants.includes(r1)),
          memory: SEED_MEMORY[r1] || [],
          recent_activity: this.activity.filter((a) => a.agent_id === r1).slice(0, 20),
        };
      }
      // Quality score (B11): the demo has no history to score, so it answers honestly with "insufficient data".
      if (r0 === "quality" && r1 === "agents") return mockQuality(this.agents);
      if (r0 === "agents" && r1 && r2 === "quality") { const a = mockQuality(this.agents.filter((x) => x.id === r1)); return { methodology: a.methodology, generated_at: a.generated_at, agent: a.agents[0] }; }
      if (r0 === "agents" && r1 && r2 === "golden-cases") return [];
      // Trust ladder (B1): no decision history in the demo, so every agent is honestly on probation.
      if (r0 === "agents" && r1 && r2 === "trust" && seg[3] === "proposals") return [];
      if (r0 === "agents" && r1 && r2 === "trust") return mockTrust(this.agent(r1));
      if (r0 === "trust" && r1 === "agents") { const all = this.agents.map((a) => mockTrust(a)); return { methodology: all[0]?.methodology, generated_at: new Date().toISOString(), agents: all.map((x) => x.agent) }; }
      if (r0 === "agents" && r1 && r2 === "profile" && seg[3] === "versions") return [];
      if (r0 === "agents" && r1 && r2 === "profile") {
        return { agent_id: r1, instructions: "", creativity: "medium", skills: [], tone: "", version: 0, role_skills: [], limits: { instructions_max: 4000, skills_max: 20, skill_max_len: 40 } };
      }
      if (r0 === "agents" && r1) return this.agent(r1);
      if (r0 === "tasks" && !r1) {
        const aid = q.get("agent_id"), st = q.get("status");
        return this.tasks.filter((t) => (!aid || t.agent_id === aid) && (!st || t.status === st));
      }
      if (r0 === "tasks" && r1) return this.tasks.find((t) => t.id === r1);
      if (r0 === "requests" && !r1) return this.requests;
      if (r0 === "requests" && r1 && r2 === "audit") {
        if (!this.requests.some((r) => r.id === r1)) throw new Error(`GET /requests/${r1}/audit -> 404`);
        return this.audits.get(r1) ?? { request_id: r1, status: "none", audits: [] };
      }
      if (r0 === "requests" && r1) {
        const request = this.requests.find((r) => r.id === r1);
        const goal = request ? this.goals.refOf(request.id) : undefined;
        const helper_group = this.helpers.groupOf(r1);
        return { request: request && goal ? { ...request, goal_id: goal.id, goal } : request, tasks: this.tasks.filter((t) => t.request_id === r1), ...(helper_group ? { helper_group } : {}) };
      }
      if (r0 === "conversations" && !r1) return this.conversations;
      if (r0 === "conversations" && r1 && r2 === "messages") {
        if (this.chat.matches(r1)) return this.chat.list(r1, q.get("before"), Number(q.get("limit") || 60));
        return this.messages[r1] || [];
      }
      if (r0 === "approvals" && !r1) { const st = q.get("status"); return [...this.approvals.filter((a) => !st || a.status === st), ...this.inbox.demoApprovals(st ?? undefined)]; }
      if (r0 === "reports" && !r1) return this.reports.map((r) => this.withGoal(r));
      if (r0 === "reports" && r1 && r2 === "evidence") { // B6 evidence chain
        const rep = this.reports.find((r) => r.id === r1);
        if (!rep) throw new Error("mock: report not found");
        return this.evidence.get(r1) ?? { report_id: r1, request_id: rep.request_id, citations: [], verified: 0, total: 0 };
      }
      if (r0 === "reports" && r1) { const r = this.reports.find((x) => x.id === r1); return r ? this.withGoal(r) : r; }
      if (r0 === "activity") return this.activity.slice(0, Number(q.get("limit") || 100));
      if (r0 === "metrics") return this.metrics();
      if (r0 === "budget" && !r1) return this.budgetStatus();
      if (r0 === "healthz") return { status: "ok", mode: "simulation" };
    }
    if (method === "POST") {
      if (r0 === "agents" && r1 && r2 === "trust" && seg[3] === "evaluate") { const x = mockTrust(this.agent(r1)); return { methodology: x.methodology, agent: x.agent }; }
      if ((r0 === "messages" && !r1 || r0 === "requests") && body?.goal_id) this.goals.assertLinkable(String(body.goal_id)); // F1
      if (r0 === "messages" && !r1 && body?.customer_id && !this.customers.hasCustomer(String(body.customer_id))) throw new Error("customer not found"); // B12
      if (r0 === "messages" && !r1) this.helpers.note(String(body?.text || ""), Array.isArray(body?.attachments) ? body.attachments.length : 0, body?.helpers === true);
      if (r0 === "messages" && !r1) return this.chat.post(String(body?.conversation || "office"), String(body?.text || "").trim(), Array.isArray(body?.attachments) ? body.attachments.map(String) : [], body?.helpers === true, body?.office_id ? String(body.office_id) : undefined);
      if (r0 === "requests" && r1 && r2 === "cancel") return this.cancelRequest(r1);
      if (r0 === "requests") {
        const cid = body?.customer_id ? String(body.customer_id) : "";
        if (cid && !this.customers.hasCustomer(cid)) throw new Error("customer not found");
        const id = await this.startRequest(String(body?.text || "").trim(), body?.rehearsal === true);
        if (cid) this.customers.linkRequest(id, cid); // B12: the request is scoped to the customer
        if (body?.goal_id) this.goals.linkRequest(id, String(body.goal_id)); // F1
        return { request_id: id };
      }
      if (r0 === "conversations" && r1 && r2 === "messages") {
        const conv = this.conversations.find((c) => c.id === r1);
        if (!conv) throw new Error("conversation not found");
        const target = conv.participants.find((p) => p !== "user") || "assistant";
        const text = String(body?.text || "");
        const m = this.sendMessage(conv, "user", target, "chat", text);
        this.log(null, "message.sent", `Intervención del usuario: ${text}`);
        this.replyToUser(conv, target).catch(() => {});
        return m;
      }
      if (r0 === "approvals" && r1 && r2 === "counterargument") { // devil's advocate (B8): canned, advisory, cached per approval
        const ap = this.approvals.find((a) => a.id === r1);
        if (!ap) throw new Error("not found");
        const cached = this.counter.get(r1);
        if (cached) return { ...cached, cached: true };
        const c = { approval_id: r1, advisory: true, counterargument: `Postura contraria a "${ap.title}": hacerlo ahora puede ser prematuro, y una acción de riesgo alto es difícil de deshacer.`,
          risks: ["Los datos del detalle podrían estar desactualizados.", "El alcance real puede ser mayor que el del título."],
          checks: ["Verifica la fuente de los datos.", "Pregunta si hay una opción de menor riesgo (borrador, prueba con un caso)."], cost_usd: 0.004, created_at: nowIso() };
        this.counter.set(r1, c);
        return c;
      }
      if (r0 === "approvals" && r1 && r2 === "decision") {
        const res = this.decisions.get(r1);
        if (res) { this.decisions.delete(r1); res(body?.decision === "approve" ? "approve" : "reject"); }
        return { ok: true };
      }
      if (r0 === "demo" && r1 === "reset") {
        this.gen++;
        this.art.reset();
        this.roles.reset();

        this.inbox.reset();
        this.conns.reset();
        this.rituals.reset();
        this.shield.reset();
        this.rehearsal.reset();
        this.initiatives.reset();
        this.stalls.reset();
        this.decisions.clear();
        this.caps.reset();
        mockOfficeWorld.reset(); // the demo's offices, who works where and the invitations go back to how they started
        this.seed();
        this.emit("hello", { agents: this.agents, helpers_enabled: true, helper_groups: this.helpers.all() });
        this.pushMetrics();
        return { ok: true };
      }
    }
    throw new Error(`mock: ${method} ${rawPath} not implemented`);
  }

  private async replyToUser(conv: Conversation, agentId: string) {
    await this.wait(1100);
    const a = this.agent(agentId);
    const prev = { state: a.state, activity: a.activity, task: a.current_task_id, progress: a.progress };
    const wasTalking = prev.state === "talking";
    if (!wasTalking) this.setState(agentId, "talking", "Respondiendo al usuario", prev.task, prev.progress);
    this.sendMessage(conv, agentId, "user", "answer", "Entendido. Incorporo tu indicación al trabajo en curso y te aviso si cambia el alcance.");
    await this.wait(2600);
    if (!wasTalking && this.agent(agentId).state === "talking") this.setState(agentId, prev.state, prev.activity, prev.task, prev.progress);
  }
}

export const mockBackend = new MockBackend();
