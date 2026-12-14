/**
 * Command palette entries, built from the route registry (pure; tested in
 * `CommandPalette.test.tsx`).
 */
import type { TFunction } from 'i18next';
import type { EntityHit } from '@/api/entities';
import type { Project } from '@/api/types';
import { hrefFor } from '@/nav/resolve';
import { SETTINGS_SECTIONS, SETTINGS_SECTION_LABELS, settingsPath } from '@/nav/settingsSections';
import { navItemsFor, routeById, ROUTES, SETTINGS_NAV, type NavLevel, type RouteDef } from '@/nav/routes';

export interface Command {
  id: string;
  label: string;
  hint?: string;
  to?: string;
  action?: () => void;
  keywords?: string;
  /** Header the entry is listed under (entity results and recents); pages and actions have none. */
  section?: string;
  /** The workspace entity this entry opens (recorded in the recents when chosen). */
  entity?: Pick<EntityHit, 'kind' | 'id' | 'label' | 'url' | 'group'>;
}

/** Entity search hits as palette entries, one section per group. Hits without a page are dropped. */
export function entityCommands(
  hits: readonly EntityHit[],
  label: { kind: (k: string) => string; group: (g: string) => string },
): Command[] {
  return hits
    .filter((h) => !!h.url)
    .map((h) => ({
      id: `entity:${h.kind}:${h.id}`,
      label: h.label,
      hint: label.kind(h.kind),
      to: h.url!,
      section: label.group(h.group),
      entity: { kind: h.kind, id: h.id, label: h.label, url: h.url, group: h.group },
    }));
}

/** Extra search words per route (English; matched, never shown). */
const KEYWORDS: Record<string, string> = {
  'workspace.data': 'datasets data sources upload files datos conjuntos de datos fuentes subir archivos',
  'workspace.models': 'registry register promote rollback versions registro registrar promover revertir versiones modelos',
  'workspace.deployments': 'endpoints serving drift monitoring despliegues servicio produccion deriva',
  'workspace.start': 'question business answer begin pregunta negocio respuesta empezar',
  'workspace.useCases': 'templates gallery examples plantillas galeria ejemplos casos de uso',
  'project.pipelines': 'pipeline studio train transformaciones entrenar',
  'project.quickTrain': 'wizard experiment new train quick asistente experimento nuevo entrenamiento rapido',
  'project.runs': 'runs experiments leaderboard results ejecuciones experimentos clasificacion resultados',
  // nav-personas: places that left Settings / Models, and the areas arriving soon.
  'workspace.home': 'home start dashboard overview inicio portada resumen',
  'workspace.knowledge': 'documents pdf rag ask questions files documentos preguntas archivos conocimiento',
  'workspace.metrics': 'metric definition net sales kpi governance approve definicion de metrica ventas netas indicador gobierno aprobar',
  'workspace.costs': 'cost budget spend gpu cpu hours prices idle coste presupuesto gasto precios horas inactivo',
  'workspace.schedules': 'schedules cron retrain automation programaciones automatizacion reentrenar',
  'workspace.templates': 'templates experiment config plantillas configuracion',
  'workspace.modelExtensions': 'custom metric estimator neural network byo vision metrica propia estimador red neuronal',
  'workspace.llmEndpoints': 'llm gateway provider openai anthropic budget rate limit pasarela proveedor presupuesto',
  'workspace.prompts': 'prompt registry versions alias plantilla registro versiones',
  'workspace.traces': 'traces spans otlp observability trazas observabilidad',
  'workspace.finetune': 'finetune lora qlora fine-tuning ajuste fino',
  'workspace.orchestration': 'workflow dag orchestration pipeline flujo orquestacion',
  'workspace.queries': 'sql query editor consulta',
  'workspace.explore': 'pivot explore tabla dinamica explorar',
  'workspace.science': 'science statistics chemistry physics math units signal fitting ciencia estadistica quimica fisica matematicas unidades senal ajuste',
  'workspace.dashboards': 'dashboards charts bi paneles graficos',
  'workspace.agents': 'agents tools agentes herramientas',
  'workspace.semantic': 'semantic model tables relationships measures hierarchy year to date previous period rolling modelo semantico tablas relaciones medidas jerarquia acumulado periodo anterior',
  'workspace.runCharts': 'run charts boards metric alerts graficas ejecuciones tableros alertas',
};

const SETTINGS_KEYWORDS: Record<string, string> = {
  connections: 'postgres s3 database backend credentials secrets password base de datos credenciales secretos contrasena claves',
  integrations: 'llm ai provider keys assistant webhooks git github gitlab yaml repository proveedor claves asistente repositorio integraciones',
  usage: 'billing usage plan limits facturacion uso plan limites',
  members: 'people invite roles miembros personas invitar roles equipo',
  roles: 'roles permissions custom role rbac matrix roles permisos rol personalizado matriz',
  identity: 'saml sso single sign-on scim okta entra azure ad provisioning groups 2fa mfa two-factor policy inicio de sesion unico aprovisionamiento grupos dos pasos politica',
  compute: 'workers agents gpu pools serving runtimes equipos computo agentes',
};

/** Pages that only redirect or are a parametrised duplicate: never listed. */
const SKIP = new Set(['workspace.settingsSection', 'global.workspacesList']);

function paramsOf(r: RouteDef): string[] {
  return [...r.path.matchAll(/:(\w+)/g)].map((m) => m[1]!);
}

export interface PaletteContext {
  level: NavLevel;
  wsId?: string;
  projectId?: string;
  workspaceName?: string;
  projectName?: string;
  isSuperuser: boolean;
  /** Admin-class role in this workspace (the API gates the workspace audit log on it). */
  isWorkspaceAdmin?: boolean;
  projects?: readonly Pick<Project, 'id' | 'name'>[];
}

/** The palette entries for a context, in display order (pure: tested directly). */
export function buildCommands(ctx: PaletteContext, t: TFunction<'nav'>): Command[] {
  const { wsId, projectId } = ctx;
  const ids = { wsId, projectId };
  const crumb = (key: string) => t(`crumbs.${key}` as 'crumbs.data');
  const out: Command[] = [];
  const seen = new Set<string>();
  const push = (c: Command) => {
    if (!c.to || seen.has(c.to)) return;
    seen.add(c.to);
    out.push(c);
  };
  const levelHint = (r: RouteDef): string | undefined => {
    if (r.parent) {
      const p = routeById(r.parent);
      if (typeof p.crumb === 'string') return crumb(p.crumb);
    }
    if (paramsOf(r).includes('projectId')) return ctx.projectName ?? crumb('project');
    if (r.level === 'account') return crumb('account');
    if (r.level === 'admin') return crumb('platformAdmin');
    if (paramsOf(r).includes('wsId')) return ctx.workspaceName ?? crumb('workspace');
    return undefined;
  };

  // 1. The nav of the current level, then Settings.
  for (const item of [...navItemsFor(ctx.level), ...(wsId ? [SETTINGS_NAV] : [])]) {
    const r = routeById(item.routeId);
    push({
      id: r.id,
      label: t(`sections.${item.label}`),
      // Project pages and project-filtered workspace pages name the project.
      hint:
        paramsOf(r).includes('projectId') || (ctx.level === 'project' && r.level === 'auto')
          ? ctx.projectName
          : ctx.workspaceName,
      to: hrefFor(r, ids, ctx.level),
      keywords: KEYWORDS[r.id],
    });
  }

  // 2. Every other page the ids in hand can open (static labels only).
  const groups: RouteDef[][] = [[], [], []];
  for (const r of ROUTES) {
    if (SKIP.has(r.id) || r.level === 'public' || typeof r.crumb !== 'string') continue;
    if (r.level === 'admin' && !ctx.isSuperuser) continue;
    if (r.id === 'workspace.auditLogs' && !ctx.isSuperuser && !ctx.isWorkspaceAdmin) continue;
    const need = paramsOf(r);
    if (need.some((p) => p !== 'wsId' && p !== 'projectId')) continue;
    if (need.includes('projectId') && !projectId) continue;
    if (need.includes('wsId') && !wsId) continue;
    groups[need.includes('projectId') ? 0 : need.includes('wsId') ? 1 : 2]!.push(r);
  }
  for (const r of groups.flat()) {
    const lvl: NavLevel = projectId && (r.level === 'auto' || r.level === 'project') ? 'project' : 'workspace';
    push({
      id: r.id,
      label: crumb(r.crumb as string),
      hint: levelHint(r),
      to: hrefFor(r, ids, lvl),
      keywords: KEYWORDS[r.id],
    });
  }

  // 2b. Tabs of the hubs (real routes, addressed by `?tab=` or the settings slug).
  const tabbed = (routeId: string, tab: string, label: string, hint: string, kw: string) => {
    const base = hrefFor(routeById(routeId), ids, ctx.level);
    if (!base) return;
    push({ id: `${routeId}#${tab}`, label, hint, to: `${base}${base.includes('?') ? '&' : '?'}tab=${tab}`, keywords: kw });
  };
  if (wsId) {
    tabbed('workspace.models', 'approvals', crumb('approvals'), crumb('models'), 'gate sign off promote governance aprobaciones aprobar gobierno');
    tabbed('workspace.models', 'lineage', crumb('lineage'), crumb('models'), 'provenance graph dag linaje trazabilidad grafo');
    tabbed('workspace.deployments', 'health', crumb('health'), crumb('deployments'), 'monitoring alerts latency drift data quality monitoreo alertas latencia deriva calidad de datos salud');
    for (const section of SETTINGS_SECTIONS) {
      if (section === 'general') continue;
      push({
        id: `settings:${section}`,
        label: crumb(SETTINGS_SECTION_LABELS[section]!),
        hint: crumb('settings'),
        to: settingsPath(wsId, section),
        keywords: SETTINGS_KEYWORDS[section],
      });
    }
  }
  push({ id: 'account.apiKeys', label: crumb('apiKeys'), hint: crumb('account'), to: '/account?tab=api-keys', keywords: 'token credential claves api clave credencial' });
  if (ctx.isSuperuser) {
    push({ id: 'admin.audit', label: crumb('auditLog'), hint: crumb('platformAdmin'), to: '/admin/users?tab=audit', keywords: 'audit log events auditoria registro eventos' });
    push({ id: 'admin.queues', label: crumb('queues'), hint: crumb('platformAdmin'), to: '/admin/users?tab=queues', keywords: 'worker gpu cpu depth colas trabajadores profundidad' });
  }

  // 3. Jump to another project of this workspace.
  for (const p of ctx.projects ?? []) {
    if (!wsId || p.id === projectId) continue;
    push({
      id: `project:${p.id}`,
      label: p.name,
      hint: t('palette.project'),
      to: `/workspaces/${wsId}/projects/${p.id}`,
      keywords: 'project open switch proyecto abrir cambiar',
    });
  }
  return out;
}

/** What the action commands need (kept out of the pure route-based builder above). */
export interface PaletteActions {
  wsId?: string;
  /** False for read-only workspace roles: "New project" is then left out. */
  canWrite: boolean;
  theme: 'light' | 'dark' | 'system';
  language: 'en' | 'es';
  signOut: () => void;
  setTheme: (theme: 'light' | 'dark') => void;
  setLanguage: (lng: 'en' | 'es') => void;
}

/** Commands that do something instead of navigating: new project, theme, language, sign out. */
export function buildActionCommands(a: PaletteActions, t: TFunction<'nav'>): Command[] {
  const out: Command[] = [];
  if (a.wsId && a.canWrite) {
    out.push({
      id: 'action.newProject',
      label: t('palette.newProject'),
      hint: t('palette.actions'),
      to: `/workspaces/${a.wsId}/projects?new=project`,
      keywords: 'create add nuevo proyecto crear anadir',
    });
  }
  const nextTheme = a.theme === 'dark' ? 'light' : 'dark';
  out.push({
    id: 'action.theme',
    label: nextTheme === 'dark' ? t('palette.themeDark') : t('palette.themeLight'),
    hint: t('palette.actions'),
    action: () => a.setTheme(nextTheme),
    keywords: 'theme appearance dark light tema apariencia oscuro claro modo',
  });
  const nextLang = a.language === 'es' ? 'en' : 'es';
  out.push({
    id: 'action.language',
    label: nextLang === 'es' ? t('palette.languageEs') : t('palette.languageEn'),
    hint: t('palette.actions'),
    action: () => a.setLanguage(nextLang),
    keywords: 'language idioma english spanish ingles espanol',
  });
  out.push({
    id: 'action.signOut',
    label: t('palette.signOut'),
    hint: t('palette.actions'),
    action: a.signOut,
    keywords: 'logout log out exit cerrar sesion salir',
  });
  return out;
}
