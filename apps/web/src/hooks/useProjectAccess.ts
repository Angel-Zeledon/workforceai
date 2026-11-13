import { useQuery } from '@tanstack/react-query';
import { projectMembersApi } from '@/api/endpoints';

/**
 * Query options for `['project-access', id]`. Every reader of that shared
 * cache entry must use these, so the retry policy does not depend on which
 * component mounts first. No retry: a 403/404 will not change on retry, and
 * callers have a sensible fallback while the role is unknown.
 */
export function projectAccessQuery(projectId: string | null | undefined) {
  return {
    queryKey: ['project-access', projectId] as const,
    queryFn: () => projectMembersApi.access(projectId!),
    enabled: !!projectId,
    retry: false,
  };
}

/**
 * The caller's role on a project, for hiding actions the API would refuse.
 *
 * `canEdit` stays `true` until the role is known (and if it cannot be
 * fetched), so editors see no flicker; the API enforces roles regardless.
 */
export function useProjectAccess(projectId: string | null | undefined) {
  const access = useQuery(projectAccessQuery(projectId));
  return {
    access: access.data,
    canEdit: access.data ? access.data.can_edit : true,
    canManage: access.data?.can_manage === true,
  };
}
