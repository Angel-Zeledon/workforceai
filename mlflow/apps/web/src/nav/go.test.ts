import { beforeEach, describe, expect, it } from 'vitest';
import { GO_SECTIONS, goPath } from '@/nav/go';
import { matchRoute } from '@/nav/resolve';
import { rememberProject, rememberWorkspace } from '@/nav/lastProject';

const P = '/workspaces/w1/projects/p1';

describe('goPath', () => {
  beforeEach(() => localStorage.clear());

  it('registers /go/:section in the nav registry', () => {
    expect(matchRoute('/go/data')?.route.id).toBe('global.go');
  });

  it.each([
    ['overview', P],
    ['data', '/workspaces/w1/datasets'],
    ['pipelines', `${P}/pipeline-studio`],
    ['runs', `${P}/runs`],
    ['models', '/workspaces/w1/models'],
    ['deployments', '/workspaces/w1/deployments'],
    ['use-cases', '/workspaces/w1/use-cases'],
    ['settings', '/workspaces/w1/settings'],
    ['account', '/account'],
    ['new-pipeline', `${P}/pipeline-studio`],
    ['monitoring', '/workspaces/w1/deployments?tab=health'],
    ['health', '/workspaces/w1/deployments?tab=health'],
    ['api-keys', '/account?tab=api-keys'],
    ['nope', P],
  ])('with a last project, %s -> %s', (section, to) => {
    rememberProject('u1', 'w1', 'p1');
    expect(goPath('u1', section)).toBe(to);
  });

  it('covers every documented section id', () => {
    rememberProject('u1', 'w1', 'p1');
    for (const s of GO_SECTIONS) expect(goPath('u1', s)).not.toBe('/workspaces');
  });

  it('project sections fall back to the last workspace Projects page', () => {
    rememberWorkspace('u1', 'w2');
    expect(goPath('u1', 'runs')).toBe('/workspaces/w2');
    expect(goPath('u1', 'overview')).toBe('/workspaces/w2');
    expect(goPath('u1', 'models')).toBe('/workspaces/w2/models');
  });

  it('without memory goes to the workspace list, except account', () => {
    expect(goPath('u1', 'data')).toBe('/workspaces');
    expect(goPath('u1', 'account')).toBe('/account');
  });
});
