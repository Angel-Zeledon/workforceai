import { describe, expect, it } from 'vitest';
import type { Deployment, Project, Run, Workspace } from '@/api/types';
import { ROUTES, navItemsFor, routeById, type CrumbKey, type NavEntities } from '@/nav/routes';
import {
  buildBreadcrumbs,
  hrefFor,
  matchRoute,
  parentCrumb,
  resolveNav,
  sectionHref,
} from '@/nav/resolve';
import { en } from '@/i18n/resources';

const t = (key: CrumbKey, vars?: Record<string, string>) =>
  (en.nav.crumbs[key] as string).replace(/\{\{(\w+)\}\}/g, (_, v: string) => vars?.[v] ?? '');

const ws = { id: 'w1', name: 'Studio demo' } as Workspace;
const project = { id: 'p1', workspace_id: 'w1', name: 'Juice demo' } as Project;
const run = { id: 'a1b2c3d4', workspace_id: 'w1', project_id: 'p1', experiment_id: 'e1' } as Run;

function crumbsFor(path: string, entities: NavEntities = {}, search = '') {
  const nav = resolveNav(matchRoute(path), search, entities);
  return buildBreadcrumbs({ nav, entities, t });
}

describe('route registry', () => {
  it('has unique ids and paths, and every parent exists', () => {
    expect(new Set(ROUTES.map((r) => r.id)).size).toBe(ROUTES.length);
    expect(new Set(ROUTES.map((r) => r.path)).size).toBe(ROUTES.length);
    for (const r of ROUTES) if (r.parent) expect(() => routeById(r.parent!)).not.toThrow();
  });

  it('has every crumb and title key in the English catalogue', () => {
    for (const r of ROUTES) {
      if (typeof r.crumb === 'string') expect(en.nav.crumbs[r.crumb]).toBeTruthy();
      const key = r.title.replace('app.pageTitles.', '') as keyof typeof en.common.app.pageTitles;
      expect(en.common.app.pageTitles[key]).toBeTruthy();
    }
  });

  it('nav items point at registered routes and are the same at every level', () => {
    // nav-personas: seven groups (Home, Data, Analyze, Build, AI, Ship, Automate); the preset only reorders them.
    const sections = navItemsFor('workspace').map((i) => i.section);
    expect(navItemsFor('project').map((i) => i.section)).toEqual(sections);
    expect(sections.slice(0, 3)).toEqual(['home', 'inbox', 'requests']);
    expect(new Set(sections).size).toBe(sections.length);
    expect(navItemsFor('account')).toHaveLength(0);
    for (const i of navItemsFor('project')) routeById(i.routeId);
  });
});

describe('matchRoute', () => {
  it.each([
    ['/', 'global.workspaces'],
    ['/workspaces/w1', 'workspace.home'],
    ['/workspaces/w1/projects', 'workspace.projects'],
    ['/workspaces/w1/runs/charts', 'workspace.runCharts'],
    ['/workspaces/w1/dashboards', 'workspace.dashboards'],
    ['/workspaces/w1/llm-endpoints', 'workspace.llmEndpoints'],
    ['/workspaces/w1/knowledge', 'workspace.knowledge'],
    ['/workspaces/w1/projects/p1', 'project.overview'],
    ['/workspaces/w1/projects/p1/experiments/new', 'project.quickTrain'],
    ['/workspaces/w1/projects/p1/experiments/e1', 'project.experiment'],
    ['/workspaces/w1/projects/p1/pipeline-studio/s1', 'project.pipeline'],
    ['/runs/r1', 'project.run'],
    ['/runs/r1/trials/t1', 'project.trial'],
    ['/deployments/d1', 'workspace.deployment'],
    ['/workspaces/w1/datasets/d1/profile', 'workspace.datasetProfile'],
    ['/workspaces/w1/customers', 'workspace.customers'],
    ['/workspaces/w1/settings/integrations', 'workspace.settingsSection'],
    ['/account', 'account.profile'],
  ])('%s -> %s', (path, id) => {
    expect(matchRoute(path)?.route.id).toBe(id);
  });

  it('returns null for unknown paths', () => {
    expect(matchRoute('/nope')).toBeNull();
    expect(matchRoute('/runs')).toBeNull();
  });
});

describe('resolveNav', () => {
  it('reads workspace and project from the path', () => {
    const nav = resolveNav(matchRoute('/workspaces/w1/projects/p1/pipeline-studio'), '', {});
    expect(nav).toMatchObject({ level: 'project', section: 'pipelines', wsId: 'w1', projectId: 'p1' });
  });

  it('a flat run URL takes its project from the loaded run', () => {
    expect(resolveNav(matchRoute('/runs/r1'), '', {}).level).toBe('workspace');
    const nav = resolveNav(matchRoute('/runs/r1'), '', { run });
    expect(nav).toMatchObject({ level: 'project', section: 'runs', wsId: 'w1', projectId: 'p1' });
  });

  it('a workspace-scoped list renders at project level with ?project=', () => {
    expect(resolveNav(matchRoute('/workspaces/w1/models'), '', {}).level).toBe('workspace');
    const nav = resolveNav(matchRoute('/workspaces/w1/models'), '?project=p1', {});
    expect(nav).toMatchObject({ level: 'project', section: 'models', projectId: 'p1' });
  });

  it('a deployment gets its workspace from the entity and its project from the run', () => {
    const deployment = { id: 'd1', workspace_id: 'w1', run_id: 'a1b2c3d4', endpoint_slug: 'juice-api' } as Deployment;
    expect(resolveNav(matchRoute('/deployments/d1'), '', { deployment })).toMatchObject({
      level: 'workspace',
      wsId: 'w1',
      params: { runId: 'a1b2c3d4' },
    });
    expect(resolveNav(matchRoute('/deployments/d1'), '', { deployment, run })).toMatchObject({
      level: 'project',
      section: 'deployments',
      projectId: 'p1',
    });
  });

  it('workspace-level routes ignore ?project=', () => {
    const nav = resolveNav(matchRoute('/workspaces/w1/settings/members'), '?project=p1', {});
    expect(nav).toMatchObject({ level: 'workspace', section: 'settings', projectId: undefined });
  });

  it('unknown URLs have no route and no section', () => {
    expect(resolveNav(null, '', {})).toMatchObject({ route: null, section: null });
  });
});

describe('hrefFor / sectionHref', () => {
  it('builds a link only when every param is known', () => {
    expect(hrefFor(routeById('project.runs'), { wsId: 'w1', projectId: 'p1' }, 'project')).toBe(
      '/workspaces/w1/projects/p1/runs',
    );
    expect(hrefFor(routeById('project.runs'), { wsId: 'w1' }, 'project')).toBeUndefined();
  });

  it('keeps the project context on workspace-scoped sections', () => {
    expect(sectionHref('workspace.models', { wsId: 'w1', projectId: 'p1' }, 'project')).toBe(
      '/workspaces/w1/models?project=p1',
    );
    expect(sectionHref('workspace.models', { wsId: 'w1' }, 'workspace')).toBe('/workspaces/w1/models');
  });
});

describe('buildBreadcrumbs', () => {
  it('project page: workspace > project > page', () => {
    const crumbs = crumbsFor('/workspaces/w1/projects/p1/notebooks', { workspace: ws, project });
    expect(crumbs.map((c) => c.label)).toEqual(['Studio demo', 'Juice demo', 'Notebooks']);
    expect(crumbs.map((c) => c.to)).toEqual([
      '/workspaces/w1',
      '/workspaces/w1/projects/p1',
      '/workspaces/w1/projects/p1/notebooks',
    ]);
    expect(crumbs.map((c) => c.current)).toEqual([false, false, true]);
  });

  it('run page: full chain from a flat URL (spec: Studio demo > Juice demo > Runs > Run #a1b2c3)', () => {
    const crumbs = crumbsFor('/runs/a1b2c3d4', { workspace: ws, project, run });
    expect(crumbs.map((c) => c.label)).toEqual(['Studio demo', 'Juice demo', 'Runs', 'Run #a1b2c3']);
    expect(crumbs[2]!.to).toBe('/workspaces/w1/projects/p1/runs');
  });

  it('trial page goes up to its run', () => {
    const crumbs = crumbsFor('/runs/a1b2c3d4/trials/t1', { workspace: ws, project, run });
    expect(crumbs.map((c) => c.label)).toEqual([
      'Studio demo',
      'Juice demo',
      'Runs',
      'Run #a1b2c3',
      'Model candidate',
    ]);
    expect(parentCrumb(crumbs)?.to).toBe('/runs/a1b2c3d4');
  });

  it('uses generic labels while entities load', () => {
    const crumbs = crumbsFor('/workspaces/w1/projects/p1/pipeline-studio/s1');
    expect(crumbs.map((c) => c.label)).toEqual(['Workspace', 'Project', 'Recipes', 'Recipe']);
  });

  it('hides the pipeline-studio: prefix of experiment names', () => {
    const crumbs = crumbsFor('/workspaces/w1/projects/p1/experiments/e1', {
      experiment: { id: 'e1', name: 'pipeline-studio:Pipeline A' } as NavEntities['experiment'],
    });
    expect(crumbs.at(-1)!.label).toBe('Pipeline A');
  });

  it('workspace page and settings page', () => {
    expect(crumbsFor('/workspaces/w1', { workspace: ws }).map((c) => c.label)).toEqual(['Studio demo', 'Home']);
    expect(crumbsFor('/workspaces/w1/projects', { workspace: ws }).map((c) => c.label)).toEqual(['Studio demo', 'Projects']);
    expect(crumbsFor('/workspaces/w1/settings/members', { workspace: ws }).map((c) => c.label)).toEqual([
      'Studio demo',
      'Settings',
      'Members',
    ]);
  });

  it('settings hub sections', () => {
    expect(crumbsFor('/workspaces/w1/settings', { workspace: ws }).map((c) => c.label)).toEqual(['Studio demo', 'Settings']);
    expect(crumbsFor('/workspaces/w1/settings/usage', { workspace: ws }).map((c) => c.label)).toEqual([
      'Studio demo',
      'Settings',
      'Usage & limits',
    ]);
  });

  it('project-level deployment list links carry ?project=', () => {
    const deployment = { id: 'd1', workspace_id: 'w1', run_id: 'a1b2c3d4', endpoint_slug: 'juice-api' } as Deployment;
    const crumbs = crumbsFor('/deployments/d1', { workspace: ws, project, run, deployment });
    expect(crumbs.map((c) => c.label)).toEqual(['Studio demo', 'Juice demo', 'Endpoints', 'juice-api']);
    expect(crumbs[2]!.to).toBe('/workspaces/w1/deployments?project=p1');
  });

  it('account, admin, public', () => {
    expect(crumbsFor('/account').map((c) => c.label)).toEqual(['Account']);
    expect(crumbsFor('/admin/users').map((c) => c.label)).toEqual(['Platform admin', 'Users']);
    expect(crumbsFor('/login')).toEqual([]);
    expect(crumbsFor('/nope')).toEqual([]);
  });
});
