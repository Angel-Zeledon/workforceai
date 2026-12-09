import { useQuery } from '@tanstack/react-query';
import { membersApi } from '@/api/endpoints';
import { ADMIN_WORKSPACE_ROLES, type WorkspaceRole } from '@/api/types';
import { useAuthStore } from '@/state/auth';

/** Workspace roles the API treats as read-only (backend `READ_ONLY_WORKSPACE_ROLES`). */
export const READ_ONLY_WORKSPACE_ROLES: ReadonlySet<WorkspaceRole> = new Set([
  'viewer',
  'service_account',
  'annotator',
]);

/**
 * What a workspace role may do, mirroring the API (`require_workspace_writer`
 * and the admin-only actions). `role === null` means "not known yet".
 */
export function workspaceAccessFor(role: WorkspaceRole | null, isSuperuser: boolean) {
  return {
    isAdmin: isSuperuser || (role !== null && ADMIN_WORKSPACE_ROLES.has(role)),
    canWrite: isSuperuser || role === null || !READ_ONLY_WORKSPACE_ROLES.has(role),
  };
}

/**
 * The caller's workspace role, for hiding actions the API would refuse.
 *
 * Shares the `['members', wsId]` cache with the members page. `canWrite`
 * stays `true` until the role is known to be read-only (no flicker for
 * writers; the API enforces roles regardless). `isAdmin` is only `true`
 * once confirmed: superuser or an admin-class workspace role.
 */
export function useWorkspaceAccess(wsId: string | null | undefined) {
  const me = useAuthStore((s) => s.user);
  const members = useQuery({
    queryKey: ['members', wsId],
    queryFn: () => membersApi.list(wsId!),
    enabled: !!wsId,
    // A 403/404 will not change on retry; callers fall back while the role is unknown.
    retry: false,
  });
  const role: WorkspaceRole | null =
    members.data && me ? (members.data.find((m) => m.user_id === me.id)?.role ?? null) : null;
  return {
    role,
    isLoading: members.isLoading,
    ...workspaceAccessFor(role, me?.is_superuser === true),
  };
}
