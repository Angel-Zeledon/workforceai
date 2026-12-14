// Registry of the interface assistant: what the screen can be taken to (routes and tabs) and which forms it can fill.
//
// Route ids are the ones of the server's catalog (backend/internal/uiassist/catalog.go): the server decides who may open each
// one, this is only the menu the screen offers. Labels come from the i18n catalogs, so the spoken words follow the language of
// the person; «aliases» are other words people say (any language).
//
// Forms declare semantic field names (stable across languages). A form that is really on screen registers its live handle with
// useAssistForm (useAssistForm.ts); the planner only ever sees the schema declared here plus what the handle reports.
import type { ActionDecl, FieldDecl, FieldType, FormDecl, FormHandle, OptionDecl, PlanRequest, TargetDecl } from "./types";

export interface RouteEntry { id: string; path: string; labelKey: string; aliases?: string[]; /** a main screen: it must declare a target */ main: boolean }

/** Every screen of the app the assistant can open. Order = order of ties. */
export const ROUTES: RouteEntry[] = [
  { id: "assistant", path: "/asistente", labelKey: "nav.newChat", main: true, aliases: ["chat", "asistente", "assistant"] },
  { id: "pending", path: "/needs-you", labelKey: "nav.needsYou", main: true, aliases: ["pendientes", "waiting for me"] },
  { id: "approvals", path: "/approvals/inbox", labelKey: "ua.t.approvals", main: true, aliases: ["aprobaciones", "approvals", "aprovações"] },
  { id: "requests", path: "/pedidos", labelKey: "xreq.nav", main: true, aliases: ["pedidos", "requests"] },
  { id: "office", path: "/", labelKey: "nav.office", main: true, aliases: ["inicio", "home", "oficina"] },
  { id: "chats", path: "/chats", labelKey: "nav.chats", main: true, aliases: ["conversaciones", "conversations"] },
  { id: "projects", path: "/projects", labelKey: "nav.projects", main: true, aliases: ["proyectos", "projects", "projetos"] },
  { id: "people", path: "/personas", labelKey: "personas.nav", main: true, aliases: ["mi gente", "equipo", "people", "pessoas"] },
  { id: "offices", path: "/offices", labelKey: "nav.offices", main: true, aliases: ["departamentos", "departments", "organigrama"] },
  { id: "agents", path: "/agents", labelKey: "nav.agents", main: true, aliases: ["agentes", "agents"] },
  { id: "create-agent", path: "/crear-agente", labelKey: "builder.title", main: true, aliases: ["crear agente", "nuevo agente", "create agent", "new agent"] },
  { id: "goals", path: "/goals", labelKey: "nav.goals", main: true, aliases: ["metas", "objetivos", "goals"] },
  { id: "customers", path: "/clients", labelKey: "nav.customers", main: true, aliases: ["clientes", "customers"] },
  { id: "files", path: "/files", labelKey: "nav.drive", main: true, aliases: ["archivos", "documentos", "files", "arquivos"] },
  { id: "meetings", path: "/meetings", labelKey: "nav.meetings", main: true, aliases: ["reuniones", "meetings", "reuniões"] },
  { id: "skills", path: "/skills", labelKey: "nav.skills", main: true, aliases: ["habilidades", "skills"] },
  { id: "catalog", path: "/catalogo", labelKey: "nav.catalog", main: true, aliases: ["catálogo", "catalog"] },
  { id: "connections", path: "/connections", labelKey: "nav.connections", main: true, aliases: ["conexiones", "integraciones", "integrations"] },
  { id: "settings", path: "/settings", labelKey: "nav.settings", main: true, aliases: ["ajustes", "configuración", "settings", "configurações"] },
  { id: "tasks", path: "/tareas", labelKey: "ua.t.tasks", main: true, aliases: ["mis tareas", "tareas programadas", "scheduled tasks", "tarefas"] },
  { id: "library", path: "/biblioteca", labelKey: "ua.t.library", main: true, aliases: ["biblioteca", "pedidos guiados", "guided requests"] },
  { id: "documents", path: "/documentos", labelKey: "ua.t.documents", main: true, aliases: ["documentos de la oficina", "documents"] },
  { id: "extractions", path: "/extracciones", labelKey: "ua.t.extractions", main: true, aliases: ["extracciones", "carpetas vigiladas", "watched folders"] },
  { id: "traces", path: "/trazas", labelKey: "trace.title", main: true, aliases: ["trazas", "traza", "traces"] },
  { id: "mydept", path: "/departamento", labelKey: "nav.myDept", main: true, aliases: ["mi departamento", "my department", "meu departamento"] },
  { id: "company", path: "/empresa", labelKey: "nav.company", main: true, aliases: ["empresa", "company", "dirección", "direction"] },
  { id: "direction", path: "/direccion", labelKey: "ua.t.direction", main: true, aliases: ["panel de dirección", "executive", "diretoria"] },
  { id: "developers", path: "/desarrolladores", labelKey: "dev.title", main: true, aliases: ["desarrolladores", "api", "developers"] },
  { id: "legal-hr", path: "/juridico-rrhh", labelKey: "ua.t.legalHr", main: true, aliases: ["jurídico", "recursos humanos", "rrhh", "legal", "hr"] },
  // routes with a parameter (the department): the planner picks the department; they are not menu entries
  { id: "dept", path: "/departamento/{office}", labelKey: "nav.myDept", main: false },
  { id: "dept-files", path: "/d/{office}", labelKey: "nav.department", main: false },
];

export interface TabEntry { id: string; route: string; /** query param that holds the tab */ param: string; value: string; labelKey: string; aliases?: string[] }

const dept = (value: string, labelKey: string, aliases: string[] = []): TabEntry => ({ id: `mydept.${value}`, route: "mydept", param: "tab", value, labelKey, aliases });
const setting = (value: string, labelKey: string, aliases: string[] = []): TabEntry => ({ id: `settings.${value}`, route: "settings", param: "s", value, labelKey, aliases });

/** The main tabs of the screens that have them (URL-based: ?tab= / ?s=). */
export const TABS: TabEntry[] = [
  dept("summary", "dh.tab.summary", ["resumen", "summary"]),
  dept("people", "dh.tab.people", ["personas", "people", "pessoas"]),
  dept("agents", "dh.tab.agents", ["agentes", "agents"]),
  dept("folders", "dh.tab.folders", ["carpetas", "archivos", "folders", "pastas"]),
  dept("rules", "dh.tab.rules", ["reglas", "aprobaciones", "rules", "regras"]),
  dept("budget", "dh.tab.budget", ["presupuesto", "límites", "limites", "tope", "budget", "limits", "orçamento"]),
  dept("subs", "dh.tab.subs", ["subdepartamentos", "subdepartments"]),
  dept("activity", "dh.tab.activity", ["actividad", "activity", "atividade"]),
  dept("calendar", "dh.tab.calendar", ["calendario", "calendar", "calendário"]),
  dept("work", "dh.tab.work", ["trabajo", "work", "trabalho"]),
  dept("purchases", "dh.tab.purchases", ["compras", "proveedores", "purchases", "suppliers", "fornecedores"]),
  dept("quality", "dh.tab.quality", ["calidad", "incidentes", "quality", "incidents", "qualidade"]),
  setting("members", "members.title", ["miembros", "invitar", "invitar personas", "members", "invite", "convidar"]),
  setting("security", "nav.security", ["seguridad", "security", "segurança"]),
  setting("account", "mfa.rowTitle", ["cuenta", "mi cuenta", "account", "conta"]),
  setting("data", "data.title", ["datos", "privacidad", "data", "privacy"]),
  setting("costs", "mycosts.title", ["costos", "mis costos", "costs", "custos"]),
  setting("approvals", "perm.settings.title", ["permisos de aprobación", "approval permissions"]),
  setting("rules", "rules.title", ["cómo trabajamos", "house rules"]),
  setting("voice", "vs.title", ["voz", "voice", "voz y asistente"]),
];

// ---- forms ----

export interface FormEntry {
  id: string;
  route: string;
  /** tab value (the query param of the TAB of that route) when the form lives inside a tab */
  tab?: string;
  labelKey: string;
  /** fields that do not change (the live form can add or override options) */
  fields: { name: string; labelKey: string; type: FieldType; sensitive?: boolean }[];
  /** a form whose fields come from data (the guided request's own form): the live handle declares them */
  dynamic?: boolean;
  actions: { id: string; labelKey: string; risk: ActionDecl["risk"]; bulk?: boolean }[];
}

/** The forms wired with useAssistForm. The registry test (uiActions.test.mjs) checks that each one is wired in a component and
 *  that its route exists in the server's catalog. */
export const FORMS: FormEntry[] = [
  { id: "guided-request", route: "assistant", labelKey: "ua.f.guided", dynamic: true, fields: [],
    actions: [{ id: "use", labelKey: "auto.form.use", risk: "write" }] },
  { id: "agent-builder", route: "create-agent", labelKey: "ua.f.builder",
    fields: [{ name: "name", labelKey: "builder.f.name", type: "text" }, { name: "title", labelKey: "builder.f.title", type: "text" },
      { name: "purpose", labelKey: "builder.f.purpose", type: "textarea" }, { name: "instructions", labelKey: "builder.f.instructions", type: "textarea" }],
    actions: [{ id: "next", labelKey: "ua.a.next", risk: "read" }] },
  { id: "invite-person", route: "settings", tab: "members", labelKey: "ua.f.invite",
    fields: [{ name: "email", labelKey: "auth.email", type: "email" }, { name: "role", labelKey: "members.role", type: "select" },
      { name: "team", labelKey: "e1.invite.team", type: "select" }, { name: "profession", labelKey: "e1.signup.profession", type: "select" },
      { name: "lead", labelKey: "e1.invite.lead", type: "bool" }],
    actions: [{ id: "send", labelKey: "members.invite.send", risk: "write" }] },
  { id: "budget-limits", route: "company", labelKey: "ua.f.limits",
    fields: [{ name: "default_usd", labelKey: "quota.default", type: "number" }, { name: "leader_max_usd", labelKey: "quota.leaderMax", type: "number" },
      { name: "alert_pcts", labelKey: "quota.alerts", type: "text" }],
    actions: [{ id: "save", labelKey: "adm.spend.save", risk: "write" }] },
  { id: "approval-decision", route: "approvals", labelKey: "ua.f.approval",
    fields: [{ name: "reason", labelKey: "doa.selfReason", type: "textarea" }],
    actions: [{ id: "approve", labelKey: "approvals.approve", risk: "write" }, { id: "reject", labelKey: "approvals.reject", risk: "write" },
      { id: "approve_all", labelKey: "ua.a.approveAll", risk: "write", bulk: true }] },
  { id: "scheduled-task", route: "assistant", labelKey: "ua.f.task",
    fields: [{ name: "title", labelKey: "auto.card.what", type: "text" }, { name: "instruction", labelKey: "auto.card.instruction", type: "textarea" },
      { name: "time", labelKey: "auto.card.time", type: "text" }, { name: "office", labelKey: "auto.card.office", type: "select" }],
    actions: [{ id: "confirm", labelKey: "auto.card.confirm", risk: "write" }] },
  { id: "incident-report", route: "mydept", tab: "quality", labelKey: "ua.f.incident",
    fields: [{ name: "type", labelKey: "ua.fld.incidentType", type: "select" }, { name: "occurred_on", labelKey: "ua.fld.occurredOn", type: "date" },
      { name: "location", labelKey: "ua.fld.location", type: "text" }, { name: "description", labelKey: "ua.fld.description", type: "textarea" },
      { name: "injured", labelKey: "ua.fld.injured", type: "number" }],
    actions: [{ id: "save", labelKey: "tr.save", risk: "write" }] },
  { id: "supplier-file", route: "mydept", tab: "work", labelKey: "ua.f.supplier",
    fields: [{ name: "name", labelKey: "dops.sup.name", type: "text" }, { name: "country", labelKey: "dops.sup.country", type: "text" },
      { name: "tax_id", labelKey: "dops.sup.taxId", type: "text" }, { name: "services", labelKey: "dops.sup.services", type: "bool" },
      { name: "need_insurance", labelKey: "dops.sup.needInsurance", type: "bool" }, { name: "need_contract", labelKey: "dops.sup.needContract", type: "bool" }],
    actions: [{ id: "add", labelKey: "dops.sup.add", risk: "write" }] },
];

export type Translate = (key: string, vars?: Record<string, string | number>) => string;

/** The menu of the screen, with the labels in the language of the person. */
export function targets(t: Translate): TargetDecl[] {
  const out: TargetDecl[] = ROUTES.filter((r) => r.main).map((r) => ({ id: r.id, kind: "route" as const, label: t(r.labelKey), aliases: r.aliases }));
  for (const tab of TABS) out.push({ id: tab.id, kind: "tab", label: t(tab.labelKey), route: tab.route, tab: tab.value, aliases: tab.aliases });
  return out;
}

/** The static schema of a form (labels translated), with options and values from the live handle merged in. */
export function formDecl(entry: FormEntry, t: Translate, live?: { values?: Record<string, string>; options?: Record<string, OptionDecl[]>; locked?: string[]; fields?: FieldDecl[] }): FormDecl {
  const locked = new Set(live?.locked ?? []);
  const fields: FieldDecl[] = live?.fields ?? entry.fields.map((f) => ({ name: f.name, label: t(f.labelKey), type: f.type }));
  const decl: FieldDecl[] = fields.map((f) => {
    const sensitive = f.sensitive || entry.fields.find((x) => x.name === f.name)?.sensitive || false;
    const options = live?.options?.[f.name] ?? f.options;
    return {
      ...f, ...(options ? { options } : {}),
      ...(locked.has(f.name) ? { readonly: true } : {}),
      ...(sensitive ? { sensitive: true } : {}),
      ...(!sensitive && live?.values?.[f.name] ? { value: String(live.values[f.name]).slice(0, 500) } : {}),
    };
  });
  const route = ROUTES.find((r) => r.id === entry.route);
  return {
    id: entry.id, label: t(entry.labelKey), route: route?.id ?? entry.route, ...(entry.tab ? { tab: entry.tab } : {}), fields: decl,
    actions: entry.actions.map((a) => ({ id: a.id, label: t(a.labelKey), risk: a.risk, ...(a.bulk ? { bulk: true } : {}) })),
  };
}

export const formEntry = (id: string): FormEntry | undefined => FORMS.find((f) => f.id === id);
export const routeEntry = (id: string): RouteEntry | undefined => ROUTES.find((r) => r.id === id);
export const tabEntry = (id: string): TabEntry | undefined => TABS.find((x) => x.id === id);
/** The route id of a pathname («/departamento?tab=budget» -> mydept). */
export function routeOfPath(pathname: string): string {
  const p = pathname.split("?")[0].replace(/\/+$/, "") || "/";
  const exact = ROUTES.find((r) => r.main && r.path === p);
  if (exact) return exact.id;
  if (/^\/departamento\/[^/]+$/.test(p)) return "mydept";
  if (/^\/d\/[^/]+/.test(p)) return "dept-files";
  if (p.startsWith("/approvals")) return "approvals";
  const pre = ROUTES.filter((r) => r.main && r.path !== "/" && p.startsWith(`${r.path}/`));
  return pre[0]?.id ?? "";
}

// ---- what the planner is told ----

export interface Where { pathname: string; search?: string }
export interface LiveForms { get: (id: string) => FormHandle | undefined; visible: () => string }

/** The tab open on a screen: the query param its tabs use («tab» of the department, «s» of Ajustes). */
export function tabOf(w: Where, routeId: string): string {
  const params = new URLSearchParams(w.search ?? "");
  const entry = TABS.find((x) => x.route === routeId);
  return entry ? params.get(entry.param) ?? "" : "";
}

/** The request for POST /assist/plan: the menu, the forms (with the live values and options of the ones that are mounted) and
 *  where the person is. */
export function buildRequest(utterance: string, via: "voice" | "text", t: Translate, locale: string, where: Where, live: LiveForms,
  extra: { selection?: string; office?: string } = {}): PlanRequest {
  const route = routeOfPath(where.pathname);
  const forms = FORMS.map((entry) => {
    const h = live.get(entry.id);
    const fields = h?.fields?.() ?? [];
    return formDecl(entry, t, h ? { values: h.values(), options: h.options?.(), locked: h.locked?.(), fields: fields.length ? fields : undefined } : undefined);
  });
  const vis = live.visible();
  return {
    utterance, via, locale, route, tab: tabOf(where, route) || undefined,
    targets: targets(t), forms, visible_form: vis || undefined,
    ...(extra.selection ? { selection: extra.selection.slice(0, 500) } : {}),
    ...(extra.office ? { office: extra.office } : {}),
  };
}

/** The URL that opens a tab of a screen: «/departamento?tab=budget». "" when the registry does not know that tab. */
export function tabPath(routeId: string, tab: string): string {
  const entry = TABS.find((x) => x.route === routeId && x.value === tab);
  const route = ROUTES.find((r) => r.id === routeId);
  if (!entry || !route) return "";
  return `${route.path}?${entry.param}=${encodeURIComponent(entry.value)}`;
}
