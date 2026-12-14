import { describe, expect, it } from 'vitest';
import { MAIN_NAV, NAV_GROUPS, navItemsFor, routeById } from '@/nav/routes';
import { resolveNavTarget } from '@/nav/stableNav';

const item = (s: string) => MAIN_NAV.find((i) => i.section === s)!;

describe('stable nav', () => {
  // nav-personas (U§5): seven groups; every item a registered route, the same list at every level.
  it('is the same grouped items at every level', () => {
    expect(NAV_GROUPS.map((g) => g.id)).toEqual(['home', 'data', 'analyze', 'build', 'ai', 'ship', 'automate']);
    expect(MAIN_NAV).toEqual(NAV_GROUPS.flatMap((g) => g.items));
    expect(navItemsFor('project')).toBe(navItemsFor('workspace'));
    for (const i of MAIN_NAV) routeById(i.routeId);
    // Every former top-level item is still in the nav.
    for (const s of ['start', 'projects', 'overview', 'data', 'pipelines', 'runs', 'models', 'deployments', 'reports']) {
      expect(MAIN_NAV.some((i) => i.section === s), s).toBe(true);
    }
  });

  it('places the AI tools in their own group, out of Models', () => {
    const ai = NAV_GROUPS.find((g) => g.id === 'ai')!.items.map((i) => i.routeId);
    expect(ai).toEqual(
      expect.arrayContaining(['workspace.llmEndpoints', 'workspace.prompts', 'workspace.traces', 'workspace.finetune', 'workspace.agents']),
    );
  });

  it('inside a project links to the project sections', () => {
    const ctx = { wsId: 'w1', projectId: 'p1' };
    expect(resolveNavTarget(item('overview'), ctx).to).toBe('/workspaces/w1/projects/p1');
    expect(resolveNavTarget(item('runs'), ctx).to).toBe('/workspaces/w1/projects/p1/runs');
    expect(resolveNavTarget(item('models'), ctx).to).toBe('/workspaces/w1/models?project=p1');
    expect(resolveNavTarget(item('projects'), ctx).to).toBe('/workspaces/w1/projects');
    expect(resolveNavTarget(item('home'), ctx).to).toBe('/workspaces/w1');
    expect(resolveNavTarget(item('start'), ctx).to).toBe('/workspaces/w1/start');
  });

  it('without a project uses the remembered one', () => {
    const ctx = { wsId: 'w1', rememberedProjectId: 'p9' };
    expect(resolveNavTarget(item('pipelines'), ctx).to).toBe('/workspaces/w1/projects/p9/pipeline-studio');
    expect(resolveNavTarget(item('deployments'), ctx).to).toBe('/workspaces/w1/deployments?project=p9');
  });

  it('never asks: no project and several projects goes to the workspace-wide page', () => {
    const ctx = { wsId: 'w1', projectIds: ['p1', 'p2'] };
    expect(resolveNavTarget(item('overview'), ctx)).toEqual({ to: '/workspaces/w1/projects' });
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
