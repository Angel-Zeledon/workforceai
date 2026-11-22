import { describe, expect, it } from 'vitest';
import { MAIN_NAV, MOBILE_TAB_SECTIONS, navItemsFor, routeById } from '@/nav/routes';
import { resolveNavTarget } from '@/nav/stableNav';

const item = (s: string) => MAIN_NAV.find((i) => i.section === s)!;

describe('stable nav', () => {
  it('is the same 7 items in the same order at every level', () => {
    const order = ['projects', 'overview', 'data', 'pipelines', 'runs', 'models', 'deployments'];
    expect(MAIN_NAV.map((i) => i.section)).toEqual(order);
    expect(navItemsFor('project')).toBe(navItemsFor('workspace'));
    for (const i of MAIN_NAV) routeById(i.routeId);
    expect(MOBILE_TAB_SECTIONS).toEqual(['overview', 'data', 'runs', 'deployments']);
  });

  it('inside a project links to the project sections', () => {
    const ctx = { wsId: 'w1', projectId: 'p1' };
    expect(resolveNavTarget(item('overview'), ctx).to).toBe('/workspaces/w1/projects/p1');
    expect(resolveNavTarget(item('runs'), ctx).to).toBe('/workspaces/w1/projects/p1/runs');
    expect(resolveNavTarget(item('models'), ctx).to).toBe('/workspaces/w1/models?project=p1');
    expect(resolveNavTarget(item('projects'), ctx).to).toBe('/workspaces/w1');
  });

  it('without a project uses the remembered one', () => {
    const ctx = { wsId: 'w1', rememberedProjectId: 'p9' };
    expect(resolveNavTarget(item('pipelines'), ctx).to).toBe('/workspaces/w1/projects/p9/pipeline-studio');
    expect(resolveNavTarget(item('deployments'), ctx).to).toBe('/workspaces/w1/deployments?project=p9');
  });

  it('without any project: picker for project-only items, workspace pages otherwise', () => {
    const ctx = { wsId: 'w1' };
    expect(resolveNavTarget(item('overview'), ctx)).toEqual({ picker: true });
    expect(resolveNavTarget(item('runs'), ctx)).toEqual({ picker: true });
    expect(resolveNavTarget(item('data'), ctx).to).toBe('/workspaces/w1/datasets');
    expect(resolveNavTarget(item('models'), ctx).to).toBe('/workspaces/w1/models');
  });

  it('without a workspace everything goes to the workspace list', () => {
    expect(resolveNavTarget(item('runs'), {}).to).toBe('/');
  });
});
