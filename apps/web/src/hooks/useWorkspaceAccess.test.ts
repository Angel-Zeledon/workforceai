import { describe, expect, it } from 'vitest';
import { workspaceAccessFor } from './useWorkspaceAccess';

describe('workspaceAccessFor', () => {
  it('treats viewer and service_account as read-only', () => {
    for (const role of ['viewer', 'service_account'] as const) {
      expect(workspaceAccessFor(role, false)).toEqual({ isAdmin: false, canWrite: false });
    }
  });

  it('lets writers write but keeps admin actions for admin roles', () => {
    expect(workspaceAccessFor('data_scientist', false)).toEqual({ isAdmin: false, canWrite: true });
    expect(workspaceAccessFor('member', false)).toEqual({ isAdmin: false, canWrite: true });
    expect(workspaceAccessFor('admin', false)).toEqual({ isAdmin: true, canWrite: true });
    expect(workspaceAccessFor('owner', false)).toEqual({ isAdmin: true, canWrite: true });
  });

  it('fails open while the role is unknown, but never grants admin', () => {
    expect(workspaceAccessFor(null, false)).toEqual({ isAdmin: false, canWrite: true });
  });

  it('gives a superuser everything', () => {
    expect(workspaceAccessFor('viewer', true)).toEqual({ isAdmin: true, canWrite: true });
  });
});
