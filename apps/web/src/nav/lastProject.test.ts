import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  forgetProject,
  landingPath,
  readNavMemory,
  rememberProject,
  rememberWorkspace,
  workspaceLandingPath,
} from '@/nav/lastProject';

describe('last-project memory', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.restoreAllMocks());

  it('lands on the workspace list when nothing is remembered', () => {
    expect(landingPath('u1')).toBe('/');
    expect(workspaceLandingPath('u1', 'w1')).toBe('/workspaces/w1');
  });

  it('lands on the last project, per user', () => {
    rememberProject('u1', 'w1', 'p1');
    rememberProject('u1', 'w2', 'p9');
    expect(landingPath('u1')).toBe('/workspaces/w2/projects/p9');
    expect(workspaceLandingPath('u1', 'w1')).toBe('/workspaces/w1/projects/p1');
    expect(landingPath('u2')).toBe('/');
  });

  it('falls back to the last workspace when the project is forgotten', () => {
    rememberProject('u1', 'w1', 'p1');
    forgetProject('u1', 'p1');
    expect(landingPath('u1')).toBe('/workspaces/w1');
    expect(workspaceLandingPath('u1', 'w1')).toBe('/workspaces/w1');
  });

  it('a workspace visit keeps the project memory', () => {
    rememberProject('u1', 'w1', 'p1');
    rememberWorkspace('u1', 'w2');
    expect(readNavMemory('u1')).toMatchObject({ last: { wsId: 'w1', projectId: 'p1' }, lastWorkspace: 'w2' });
  });

  it('ignores corrupt data', () => {
    localStorage.setItem('mlflow.nav-memory.v1:u1', '{not json');
    expect(readNavMemory('u1')).toEqual({ byWorkspace: {} });
    localStorage.setItem('mlflow.nav-memory.v1:u1', JSON.stringify({ last: { wsId: 1 }, byWorkspace: { w1: 2 } }));
    expect(readNavMemory('u1')).toEqual({ byWorkspace: {} });
  });

  it('survives blocked storage', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('SecurityError');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('QuotaExceededError');
    });
    expect(() => rememberProject('u1', 'w1', 'p1')).not.toThrow();
    expect(landingPath('u1')).toBe('/');
  });
});
