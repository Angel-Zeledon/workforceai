/**
 * Pure navigation logic (no React): match a pathname against the registry,
 * resolve the effective level / ids, and build the breadcrumb trail. The
 * hooks in `useNavContext.ts` / `useBreadcrumbs.ts` wire these to the router
 * and the API; tests exercise them directly.
 */
import { generatePath, matchRoutes } from 'react-router-dom';
import {
  ROUTES,
  routeById,
  type CrumbArgs,
  type NavEntities,
  type NavLevel,
  type NavSection,
  type RouteDef,
} from '@/nav/routes';

export type NavParams = Readonly<Record<string, string | undefined>>;

export interface RouteMatch {
  route: RouteDef;
  /** Params of the matched pattern. */
  params: NavParams;
}

const ROUTE_OBJECTS = ROUTES.map((r) => ({ id: r.id, path: r.path }));

/** The registry entry for a pathname (ranked: `experiments/new` beats `experiments/:id`). */
export function matchRoute(pathname: string): RouteMatch | null {
  const matches = matchRoutes(ROUTE_OBJECTS, pathname);
  const leaf = matches?.[matches.length - 1];
  if (!leaf) return null;
  return { route: routeById(leaf.route.id), params: leaf.params };
}

export interface ResolvedNav {
  route: RouteDef | null;
  level: NavLevel;
  section: NavSection | null;
  wsId?: string;
  projectId?: string;
  /** Pattern params plus the ids derived from loaded entities (wsId, projectId, runId). */
  params: NavParams;
}

/**
 * Effective level, section and ids for a match. Workspace and project come
 * from the path, then `?project=`, then the loaded entities (a run knows its
 * project; a deployment knows its workspace and run).
 */
export function resolveNav(
  match: RouteMatch | null,
  search: string,
  entities: NavEntities,
): ResolvedNav {
  if (!match) return { route: null, level: 'global', section: null, params: {} };
  const { route, params } = match;
  const query = new URLSearchParams(search);
  const wsId =
    params.wsId ??
    entities.run?.workspace_id ??
    entities.deployment?.workspace_id ??
    entities.trial?.workspace_id ??
    entities.model?.workspace_id ??
    undefined;
  const projectId =
    params.projectId ??
    (query.get('project') || undefined) ??
    entities.run?.project_id ??
    entities.model?.project_id ??
    undefined;
  const runId = params.runId ?? entities.trial?.run_id ?? entities.deployment?.run_id ?? undefined;
  let level: NavLevel;
  if (route.level === 'auto') level = projectId && wsId ? 'project' : 'workspace';
  else level = route.level;
  return {
    route,
    level,
    section: route.section,
    wsId: wsId || undefined,
    projectId: level === 'project' ? projectId : undefined,
    params: { ...params, wsId, projectId: level === 'project' ? projectId : undefined, runId },
  };
}

/**
 * URL of a registry route for the given params, or `undefined` when a param
 * is missing (the crumb then renders as plain text). Workspace-scoped `auto`
 * routes (`/workspaces/:wsId/models`) carry `?project=` at project level so
 * the project context survives the jump; flat entity URLs (`/runs/:runId`)
 * do not need it.
 */
export function hrefFor(route: RouteDef, params: NavParams, level: NavLevel): string | undefined {
  const needed = [...route.path.matchAll(/:(\w+)/g)].map((m) => m[1]!);
  if (needed.some((p) => !params[p])) return undefined;
  const path = generatePath(route.path, params as Record<string, string>);
  const workspaceScoped = needed.includes('wsId') && !needed.includes('projectId');
  if (route.level === 'auto' && level === 'project' && params.projectId && workspaceScoped) {
    return `${path}?project=${encodeURIComponent(params.projectId)}`;
  }
  return path;
}

/** Link target of a nav section item (`PROJECT_NAV` / `WORKSPACE_NAV`). */
export function sectionHref(routeId: string, ids: { wsId?: string; projectId?: string }, level: NavLevel) {
  return hrefFor(routeById(routeId), { wsId: ids.wsId, projectId: ids.projectId }, level);
}

export interface Crumb {
  /** Route id, or `root.workspace` / `root.project` / `root.admin`. */
  id: string;
  label: string;
  /** Link target; `undefined` when it cannot be built yet. */
  to?: string;
  /** True for the last crumb (the current page). */
  current: boolean;
}

export interface BuildCrumbsArgs {
  nav: ResolvedNav;
  entities: NavEntities;
  t: CrumbArgs['t'];
}

/**
 * The trail for a page: level root crumbs (workspace, project, platform
 * admin) followed by the route's parent chain, ending in the page itself.
 * Public pages and unknown URLs have no trail.
 */
export function buildBreadcrumbs({ nav, entities, t }: BuildCrumbsArgs): Crumb[] {
  const { route, level, params } = nav;
  if (!route || level === 'public') return [];
  const crumbs: Omit<Crumb, 'current'>[] = [];
  if ((level === 'workspace' || level === 'project') && nav.wsId) {
    crumbs.push({
      id: 'root.workspace',
      label: entities.workspace?.name ?? t('workspace'),
      to: `/workspaces/${nav.wsId}`,
    });
  }
  if (level === 'project' && nav.wsId && nav.projectId) {
    crumbs.push({
      id: 'root.project',
      label: entities.project?.name ?? t('project'),
      to: `/workspaces/${nav.wsId}/projects/${nav.projectId}`,
    });
  }
  if (level === 'admin') crumbs.push({ id: 'root.admin', label: t('platformAdmin'), to: '/admin/users' });

  const chain: RouteDef[] = [];
  for (let r: RouteDef | undefined = route; r; r = r.parent ? routeById(r.parent) : undefined) {
    chain.unshift(r);
  }
  for (const r of chain) {
    const label = typeof r.crumb === 'function' ? r.crumb({ params, entities, t }) : t(r.crumb);
    crumbs.push({ id: r.id, label, to: hrefFor(r, params, level) });
  }
  return crumbs.map((c, i) => ({ ...c, current: i === crumbs.length - 1 }));
}

/** The crumb "up" goes to (mobile up-arrow): the nearest linked ancestor. */
export function parentCrumb(crumbs: readonly Crumb[]): Crumb | undefined {
  for (let i = crumbs.length - 2; i >= 0; i--) if (crumbs[i]!.to) return crumbs[i];
  return undefined;
}
