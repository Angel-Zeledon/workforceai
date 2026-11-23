import { describe, expect, it } from 'vitest';
import { ROUTES } from '@/nav/routes';
import { buildBreadcrumbs, resolveNav, matchRoute } from '@/nav/resolve';
import type { NavEntities } from '@/nav/routes';

describe('breadcrumb parents are links', () => {
  const t = (k: string) => k;
  const entities: NavEntities = {
    run: { id: 'r1', project_id: 'p1', workspace_id: 'w1' } as never,
    trial: { id: 't1', run_id: 'r1', workspace_id: 'w1' } as never,
    deployment: { id: 'd1', run_id: 'r1', workspace_id: 'w1' } as never,
    model: { id: 'm1', workspace_id: 'w1', project_id: 'p1' } as never,
  };
  const fill = (path: string) =>
    path
      .replace(':wsId', 'w1')
      .replace(':projectId', 'p1')
      .replace(':runId', 'r1')
      .replace(':trialId', 't1')
      .replace(':specId', 's1')
      .replace(':experimentId', 'e1')
      .replace(':dataSourceId', 'ds1')
      .replace(':modelId', 'm1')
      .replace(':deploymentId', 'd1')
      .replace(':settingsTab', 'general')
      .replace(':section', 'data');
  for (const r of ROUTES.filter((x) => x.level !== 'public' && !x.id.startsWith('global.go'))) {
    it(r.id, () => {
      const url = fill(r.path);
      const match = matchRoute(url)!;
      const nav = resolveNav(match, '', entities);
      const crumbs = buildBreadcrumbs({ nav, entities, t: t as never });
      for (const c of crumbs.filter((x) => !x.current)) expect(c.to, `${c.id} in ${url}`).toBeTruthy();
    });
  }
});
