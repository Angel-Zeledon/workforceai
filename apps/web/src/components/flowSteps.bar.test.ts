import { describe, expect, it } from 'vitest';
import { currentFlowStep, flowHrefs } from '@/components/flowSteps';
import { ROUTES } from '@/nav/routes';
import { buildBreadcrumbs, resolveNav, matchRoute } from '@/nav/resolve';
import type { NavEntities } from '@/nav/routes';

describe('currentFlowStep', () => {
  it.each([
    ['workspace.data', 'data'],
    ['workspace.dataset', 'data'],
    ['workspace.datasetProfile', 'data'],
    ['project.pipelines', 'pipeline'],
    ['project.pipeline', 'pipeline'],
    ['project.quickTrain', 'train'],
    ['project.runs', 'train'],
    ['project.experiment', 'train'],
    ['project.runModelCard', 'compare'],
    ['project.trial', 'compare'],
    ['workspace.models', 'compare'],
    ['workspace.model', 'compare'],
    ['workspace.deployments', 'deploy'],
    ['workspace.deployment', 'monitor'],
    ['project.overview', null],
    ['project.notebooks', null],
    ['project.analyses', null],
  ] as const)('%s -> %s', (routeId, step) => {
    expect(currentFlowStep({ routeId })).toBe(step);
  });

  it('deployments health tab is Monitor', () => {
    expect(currentFlowStep({ routeId: 'workspace.deployments', tab: 'health' })).toBe('monitor');
  });

  it('a run follows its tab, then its status', () => {
    expect(currentFlowStep({ routeId: 'project.run', tab: 'log' })).toBe('train');
    expect(currentFlowStep({ routeId: 'project.run', tab: 'leaderboard' })).toBe('compare');
    expect(currentFlowStep({ routeId: 'project.run', runStatus: 'running' })).toBe('train');
    expect(currentFlowStep({ routeId: 'project.run', runStatus: 'failed' })).toBe('train');
    expect(currentFlowStep({ routeId: 'project.run', runStatus: 'succeeded' })).toBe('compare');
    expect(currentFlowStep({ routeId: 'project.run' })).toBeNull();
  });

  it('is null on pages the bar is not for', () => {
    for (const id of [
      'workspace.projects',
      'workspace.settings',
      'account.profile',
      'admin.users',
      'global.workspaces',
      'public.login',
    ]) {
      expect(currentFlowStep({ routeId: id })).toBeNull();
    }
  });
});

describe('flowHrefs', () => {
  it('goes to the list screens when nothing exists yet', () => {
    expect(flowHrefs({ wsId: 'w', projectId: 'p' })).toEqual({
      data: '/workspaces/w/datasets?project=p',
      pipeline: '/workspaces/w/projects/p/pipeline-studio',
      train: '/workspaces/w/projects/p/runs',
      compare: '/workspaces/w/projects/p/runs',
      deploy: '/workspaces/w/deployments?project=p',
      monitor: '/workspaces/w/deployments?project=p&tab=health',
    });
  });

  it('goes to the real detail screens when they exist', () => {
    const h = flowHrefs({
      wsId: 'w',
      projectId: 'p',
      pipelineId: 's1',
      inFlightRunId: 'r2',
      resultRunId: 'r1',
      deploymentId: 'd1',
    });
    expect(h.pipeline).toBe('/workspaces/w/projects/p/pipeline-studio/s1');
    expect(h.train).toBe('/runs/r2?tab=log');
    expect(h.compare).toBe('/runs/r1?tab=leaderboard');
    expect(h.monitor).toBe('/deployments/d1');
  });
});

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
