import { useQuery } from '@tanstack/react-query';
import { projectMembersApi } from '@/api/endpoints';

/**
 * The caller's role on a project, for hiding actions the API would refuse.
 *
 * `canEdit` stays `true` until the role is known (and if it cannot be
 * fetched), so editors see no flicker; the API enforces roles regardless.
 */
export function useProjectAccess(projectId: string | null | undefined) {
  const access = useQuery({
    queryKey: ['project-access', projectId],
    queryFn: () => projectMembersApi.access(projectId!),
    enabled: !!projectId,
    retry: false,
  });
  return {
    access: access.data,
    canEdit: access.data ? access.data.can_edit : true,
    canManage: access.data?.can_manage === true,
  };
}
