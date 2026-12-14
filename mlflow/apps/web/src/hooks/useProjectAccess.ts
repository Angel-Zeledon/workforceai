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
 * Fail closed: `canEdit` and `canManage` are `false` until the role is known,
 * and stay `false` if it cannot be fetched, so a viewer never sees Train,
 * Promote or Delete flash up (or stay up after a failed fetch). `loading` is
 * `true` while the role is unknown and still resolvable; callers show a
 * skeleton or a disabled control then, and a plain "hidden" once it settled.
 * The API enforces roles regardless.
 */
export function useProjectAccess(projectId: string | null | undefined) {
  const access = useQuery(projectAccessQuery(projectId));
  return {
    access: access.data,
    /** The role is not known yet (no project id, or the fetch is in flight). */
    loading: !access.data && !access.isError,
    canEdit: access.data?.can_edit === true,
    canManage: access.data?.can_manage === true,
  };
}
