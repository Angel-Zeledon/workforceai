/**
 * Members tab of a project: every workspace member with their project role.
 *
 * Roles layer on workspace membership: workspace admins are owners of every
 * project (not editable here), members with an explicit grant show it, and
 * everyone else gets the instance default role (or no access when the
 * default is `none`). Owners can grant, change or drop explicit roles;
 * everyone else sees the list read-only.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { ShieldCheck, Users } from 'lucide-react';
import { projectMembersApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ProjectMember, ProjectRole } from '@/api/types';
import { EmptyState } from '@/components/ui/EmptyState';
import { Select } from '@/components/ui/Select';

export interface ProjectMembersSectionProps {
  workspaceId: string;
  projectId: string;
}

const ROLE_LABEL: Record<ProjectRole, string> = {
  viewer: 'Viewer',
  editor: 'Editor',
  owner: 'Owner',
};

const ROLE_HELP: Record<ProjectRole, string> = {
  viewer: 'read everything, comment threads included',
  editor: 'also create, run, edit and comment',
  owner: 'also manage roles and delete the project',
};

const DEFAULT = 'default';

/** Label of the "no explicit role" option: what this member really gets. */
function defaultLabel(role: ProjectRole | null): string {
  return role ? `${ROLE_LABEL[role]} (default)` : 'No access (default)';
}

export function ProjectMembersSection({ workspaceId, projectId }: ProjectMembersSectionProps) {
  const qc = useQueryClient();
  const access = useQuery({
    queryKey: ['project-access', projectId],
    queryFn: () => projectMembersApi.access(projectId),
    enabled: !!projectId,
  });
  const members = useQuery({
    queryKey: ['project-members', projectId],
    queryFn: () => projectMembersApi.list(projectId),
    enabled: !!projectId,
  });
  const [rowError, setRowError] = useState<{ userId: string; message: string } | null>(null);

  const setRole = useMutation({
    mutationFn: async ({ m, value }: { m: ProjectMember; value: string }) => {
      if (value === DEFAULT) {
        if (m.explicit_role) await projectMembersApi.remove(projectId, m.user_id);
        return;
      }
      const role = value as ProjectRole;
      if (m.explicit_role) await projectMembersApi.change(projectId, m.user_id, role);
      else await projectMembersApi.grant(projectId, { user_id: m.user_id, role });
    },
    onMutate: () => setRowError(null),
    onError: (err, { m }) => setRowError({ userId: m.user_id, message: errorMessage(err) }),
    onSettled: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: ['project-members', projectId] }),
        qc.invalidateQueries({ queryKey: ['project-access', projectId] }),
      ]),
  });

  const canManage = access.data?.can_manage === true;
  const defaultRole = members.data?.default_role ?? access.data?.default_role ?? 'editor';
  const items = members.data?.items ?? [];

  return (
    <section aria-label="Project members" className="space-y-3">
      <div className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 text-[13px] text-ink-600 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-300">
        <p>
          {defaultRole === 'none' ? (
            <>
              Projects are private on this instance: only workspace admins and members given a
              role below can open this project.
            </>
          ) : (
            <>
              Workspace members without a project role get{' '}
              <span className="font-medium text-ink-900 dark:text-ink-50">
                {ROLE_LABEL[defaultRole as ProjectRole] ?? defaultRole}
              </span>{' '}
              access. Workspace viewers and service accounts are read-only: they can only be
              project viewers. Workspace admins own every project.
            </>
          )}
        </p>
        <ul className="mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-ink-500">
          {(Object.keys(ROLE_LABEL) as ProjectRole[]).map((r) => (
            <li key={r}>
              <span className="font-medium text-ink-700 dark:text-ink-200">{ROLE_LABEL[r]}</span>{' '}
              — {ROLE_HELP[r]}
            </li>
          ))}
        </ul>
        {!canManage && access.data && (
          <p className="mt-1.5 text-xs text-ink-500">
            Only project owners can change roles. To add someone new, ask a workspace admin to
            invite them on the{' '}
            <Link to={`/workspaces/${workspaceId}/members`} className="text-accent-600 hover:underline dark:text-accent-400">
              workspace members
            </Link>{' '}
            page.
          </p>
        )}
      </div>

      {members.isLoading && <p className="text-sm text-ink-500">Loading members…</p>}
      {members.error && <p className="error">{errorMessage(members.error)}</p>}
      {members.data && items.length === 0 && (
        <EmptyState icon={Users} title="No members" description="This workspace has no members yet." />
      )}

      {items.length > 0 && (
        <ul className="divide-y divide-[#f1f1f3] rounded-xl border border-[#ececef] bg-white dark:divide-ink-800 dark:border-ink-800 dark:bg-ink-900">
          {items.map((m) => {
            const admin = m.source === 'workspace_admin';
            const value = m.explicit_role ?? DEFAULT;
            return (
              <li
                key={m.user_id}
                data-testid={`member-${m.user_id}`}
                className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3.5 py-2.5"
              >
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-1.5 truncate text-[13.5px] font-medium text-ink-900 dark:text-ink-50">
                    <span className="truncate">{m.display_name || m.email}</span>
                    {!m.is_active && <span className="pill-neutral text-[10px]">inactive</span>}
                  </p>
                  <p className="truncate text-xs text-ink-500">
                    {m.email}
                    <span className="mx-1 text-ink-300 dark:text-ink-600">·</span>
                    <span className="font-mono">@{m.handle}</span>
                    <span className="mx-1 text-ink-300 dark:text-ink-600">·</span>
                    workspace {m.workspace_role.replace('_', ' ')}
                  </p>
                </div>
                <div className="flex w-full items-center justify-end gap-2 sm:w-auto">
                  {admin ? (
                    <span className="inline-flex items-center gap-1 text-[13px] text-ink-700 dark:text-ink-200">
                      <ShieldCheck className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
                      Owner
                      <span className="text-xs text-ink-400">(workspace admin)</span>
                    </span>
                  ) : canManage ? (
                    <Select
                      aria-label={`Project role for ${m.display_name || m.email}`}
                      className="w-full sm:w-48"
                      value={value}
                      disabled={setRole.isPending}
                      onChange={(v) => {
                        if (v !== value) setRole.mutate({ m, value: v });
                      }}
                      options={[
                        { value: DEFAULT, label: defaultLabel(m.default_role) },
                        ...(Object.keys(ROLE_LABEL) as ProjectRole[]).map((r) => ({
                          value: r,
                          label: ROLE_LABEL[r],
                          // Read-only workspace roles are capped at viewer (API: 400).
                          disabled: m.workspace_read_only && r !== 'viewer',
                        })),
                      ]}
                    />
                  ) : (
                    <span className="text-[13px] text-ink-700 dark:text-ink-200">
                      {m.role ? ROLE_LABEL[m.role] : 'No access'}
                      {m.source === 'default' && (
                        <span className="ml-1 text-xs text-ink-400">(default)</span>
                      )}
                    </span>
                  )}
                </div>
                {rowError?.userId === m.user_id && (
                  <p className="error w-full">{rowError.message}</p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
