import { describe, expect, it } from 'vitest';
import { MAIN_NAV, MOBILE_TAB_SECTIONS, navItemsFor, routeById } from '@/nav/routes';
import { resolveNavTarget } from '@/nav/stableNav';

const item = (s: string) => MAIN_NAV.find((i) => i.section === s)!;

describe('stable nav', () => {
  // "Start with a question" first (WAVE8-ONBOARD) and "Reports" last (WAVE12-TRACKSRV): 9 items.
  it('is the same 9 items in the same order at every level', () => {
    const order = ['start', 'projects', 'overview', 'data', 'pipelines', 'runs', 'models', 'deployments', 'reports'];
    expect(MAIN_NAV.map((i) => i.section)).toEqual(order);
    expect(navItemsFor('project')).toBe(navItemsFor('workspace'));
    for (const i of MAIN_NAV) routeById(i.routeId);
    expect(MOBILE_TAB_SECTIONS).toEqual(['data', 'pipelines', 'runs', 'deployments']);
  });

  it('inside a project links to the project sections', () => {
    const ctx = { wsId: 'w1', projectId: 'p1' };
    expect(resolveNavTarget(item('overview'), ctx).to).toBe('/workspaces/w1/projects/p1');
    expect(resolveNavTarget(item('runs'), ctx).to).toBe('/workspaces/w1/projects/p1/runs');
    expect(resolveNavTarget(item('models'), ctx).to).toBe('/workspaces/w1/models?project=p1');
    expect(resolveNavTarget(item('projects'), ctx).to).toBe('/workspaces/w1');
    expect(resolveNavTarget(item('start'), ctx).to).toBe('/workspaces/w1/start');
  });

  it('without a project uses the remembered one', () => {
    const ctx = { wsId: 'w1', rememberedProjectId: 'p9' };
    expect(resolveNavTarget(item('pipelines'), ctx).to).toBe('/workspaces/w1/projects/p9/pipeline-studio');
    expect(resolveNavTarget(item('deployments'), ctx).to).toBe('/workspaces/w1/deployments?project=p9');
  });

  it('never asks: no project and several projects goes to the workspace-wide page', () => {
    const ctx = { wsId: 'w1', projectIds: ['p1', 'p2'] };
    expect(resolveNavTarget(item('overview'), ctx)).toEqual({ to: '/workspaces/w1' });
    expect(resolveNavTarget(item('pipelines'), ctx)).toEqual({ to: '/workspaces/w1/pipelines' });
    expect(resolveNavTarget(item('runs'), ctx)).toEqual({ to: '/workspaces/w1/runs' });
    expect(resolveNavTarget(item('data'), ctx).to).toBe('/workspaces/w1/datasets');
    expect(resolveNavTarget(item('models'), ctx).to).toBe('/workspaces/w1/models');
    // Projects still loading: same workspace-wide target, no picker.
    expect(resolveNavTarget(item('runs'), { wsId: 'w1' })).toEqual({ to: '/workspaces/w1/runs' });
  });

  it('the project in the URL wins over the remembered one', () => {
    const ctx = { wsId: 'w1', projectId: 'p1', rememberedProjectId: 'p2', projectIds: ['p1', 'p2'] };
    expect(resolveNavTarget(item('runs'), ctx).to).toBe('/workspaces/w1/projects/p1/runs');
  });

  it('a remembered project that no longer exists is skipped', () => {
    const ctx = { wsId: 'w1', rememberedProjectId: 'gone', projectIds: ['p1', 'p2'] };
    expect(resolveNavTarget(item('runs'), ctx).to).toBe('/workspaces/w1/runs');
  });

  it('the only project of the workspace is used when nothing is remembered', () => {
    const ctx = { wsId: 'w1', projectIds: ['p7'] };
    expect(resolveNavTarget(item('overview'), ctx).to).toBe('/workspaces/w1/projects/p7');
    expect(resolveNavTarget(item('pipelines'), ctx).to).toBe('/workspaces/w1/projects/p7/pipeline-studio');
    expect(resolveNavTarget(item('runs'), ctx).to).toBe('/workspaces/w1/projects/p7/runs');
  });

  it('remembered beats the single-project rule and a stale one falls back to it', () => {
    expect(resolveNavTarget(item('runs'), { wsId: 'w1', rememberedProjectId: 'p1', projectIds: ['p1'] }).to).toBe(
      '/workspaces/w1/projects/p1/runs',
    );
    expect(resolveNavTarget(item('runs'), { wsId: 'w1', rememberedProjectId: 'gone', projectIds: ['p7'] }).to).toBe(
      '/workspaces/w1/projects/p7/runs',
    );
  });

  it('without a workspace everything goes to the workspace list', () => {
    expect(resolveNavTarget(item('runs'), {}).to).toBe('/');
  });
});
