/**
 * /workspaces/:wsId/members — list / invite / change-role / remove members.
 *
 * Admin-gated actions degrade gracefully: non-admins see a read-only member
 * list. Admins see inline role selects + remove buttons + an invite form.
 * The last-admin guard on the server is mirrored in the UI — the dropdown
 * for the sole admin is disabled.
 */

import { useId, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { membersApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { ADMIN_WORKSPACE_ROLES, type CustomRole, type InviteRequest, type MemberRead, type PatchRoleRequest, type WorkspaceRole } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { formatDate } from '@/i18n/format';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';

const ROLE_OPTIONS: WorkspaceRole[] = [
  'owner',
  'admin',
  'project_admin',
  'ml_engineer',
  'data_scientist',
  'member',
  'analyst',
  'annotator',
  'viewer',
  'service_account',
  'annotator',
];

/** Catalogue key for each workspace role (the select value stays the API enum). */
const ROLE_LABEL = {
  owner: 'roles.owner',
  admin: 'roles.admin',
  project_admin: 'roles.project_admin',
  ml_engineer: 'roles.ml_engineer',
  data_scientist: 'roles.data_scientist',
  member: 'roles.member',
  analyst: 'roles.analyst',
  annotator: 'roles.annotator',
  viewer: 'roles.viewer',
  service_account: 'roles.service_account',
  annotator: 'roles.annotator',
} as const satisfies Record<WorkspaceRole, string>;

/** Invite body for a select value: a built-in role, or `custom:<id>` (sent with its base role). */
function inviteBody(email: string, value: string, customRoles: CustomRole[]): InviteRequest {
  if (value.startsWith('custom:')) {
    const id = value.slice('custom:'.length);
    const cr = customRoles.find((c) => c.id === id);
    return { email, role: (cr?.base_role ?? 'member') as WorkspaceRole, custom_role_id: id };
  }
  return { email, role: value as WorkspaceRole };
}

export function WorkspaceMembers() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const me = useAuthStore((s) => s.user);
  const { t } = useTranslation('admin');

  const members = useQuery({
    queryKey: ['members', wsId],
    queryFn: () => membersApi.list(wsId),
    enabled: !!wsId,
  });

  // My own role — determines whether to show admin actions. Compute from
  // the members list we already fetched; no extra query required.
  const myRole: WorkspaceRole | null = useMemo(() => {
    if (!members.data || !me) return null;
    const mine = members.data.find((m) => m.user_id === me.id);
    return mine?.role ?? null;
  }, [members.data, me]);

  const isAdmin =
    (myRole !== null && ADMIN_WORKSPACE_ROLES.has(myRole)) ||
    me?.is_superuser === true;
  // Drive the last-admin guard in the UI. Mirrors the server check
  // (any admin-class role counts; see ADMIN_WORKSPACE_ROLES).
  const adminCount = useMemo(
    () =>
      (members.data ?? []).filter((m) => ADMIN_WORKSPACE_ROLES.has(m.role)).length,
    [members.data],
  );

  // Custom roles of the workspace, offered next to the built-in ones (admins only).
  const customRoles = useQuery({
    queryKey: ['custom-roles', wsId],
    queryFn: () => membersApi.customRoles(wsId),
    enabled: !!wsId && isAdmin,
  });

  // ────────── invite form
  const [inviteEmail, setInviteEmail] = useState('');
  // A built-in role id, or `custom:<id>` for a workspace custom role.
  const [inviteRole, setInviteRole] = useState<string>('member');

  const [invited, setInvited] = useState<string | null>(null);
  // The members page and the Settings > General tile count members under different keys.
  const refreshMembers = () => {
    qc.invalidateQueries({ queryKey: ['members', wsId] });
    qc.invalidateQueries({ queryKey: ['workspaces', wsId, 'members'] });
  };

  const invite = useMutation({
    mutationFn: () =>
      membersApi.invite(wsId, inviteBody(inviteEmail.trim(), inviteRole, customRoles.data ?? [])),
    onSuccess: () => {
      setInvited(inviteEmail.trim());
      setInviteEmail('');
      setInviteRole('member');
      refreshMembers();
    },
  });

  const changeRole = useMutation({
    mutationFn: ({ userId, body }: { userId: string; body: PatchRoleRequest }) =>
      membersApi.changeRole(wsId, userId, body),
    onSuccess: refreshMembers,
  });

  const remove = useMutation({
    mutationFn: (userId: string) => membersApi.remove(wsId, userId),
    onSuccess: refreshMembers,
  });

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, members.data?.length ?? 0);

  // Removing someone, or lowering your own role, asks first (in a dialog, not window.confirm).
  const [confirmAction, setConfirmAction] = useState<
    { kind: 'remove'; m: MemberRead } | { kind: 'demote'; m: MemberRead; body: PatchRoleRequest } | null
  >(null);
  const runConfirmed = () => {
    if (!confirmAction) return;
    if (confirmAction.kind === 'remove') remove.mutate(confirmAction.m.user_id);
    else changeRole.mutate({ userId: confirmAction.m.user_id, body: confirmAction.body });
    setConfirmAction(null);
  };

  return (
    <div className="space-y-8">
      <SectionHeader
        title={t('workspaceMembers.title')}
        description={isAdmin ? t('workspaceMembers.subtitleAdmin') : t('workspaceMembers.subtitleReadOnly')}
      />

      {/* ────────── invite form (admins only) */}
      {isAdmin && (
        <div className="card">
          <h2 className="text-sm font-medium text-ink-900 dark:text-ink-50 mb-4">{t('workspaceMembers.inviteTitle')}</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setInvited(null);
              if (inviteEmail.trim() && !invite.isPending) invite.mutate();
            }}
            className="flex flex-wrap items-end gap-3"
          >
            <div className="flex-1 min-w-60">
              <HelpLabel htmlFor="inv-email" help="workspace.invitation">
                {t('workspaceMembers.emailLabel')}
              </HelpLabel>
              <input
                id="inv-email"
                type="email"
                className="input"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder={t('workspaceMembers.emailPlaceholder')}
                required
              />
            </div>
            <div>
              <HelpLabel htmlFor="inv-role" help="workspace.memberRole">
                {t('workspaceMembers.roleLabel')}
              </HelpLabel>
              <select
                id="inv-role"
                className="input"
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value)}
              >
                {(customRoles.data ?? []).length > 0 ? (
                  <>
                    <optgroup label={t('workspaceMembers.builtinRoles')}>
                      {ROLE_OPTIONS.map((r) => (
                        <option key={r} value={r}>
                          {t(ROLE_LABEL[r])}
                        </option>
                      ))}
                    </optgroup>
                    <optgroup label={t('workspaceMembers.customRoles')}>
                      {(customRoles.data ?? []).map((c) => (
                        <option key={c.id} value={`custom:${c.id}`}>
                          {c.name}
                        </option>
                      ))}
                    </optgroup>
                  </>
                ) : (
                  ROLE_OPTIONS.map((r) => (
                    <option key={r} value={r}>
                      {t(ROLE_LABEL[r])}
                    </option>
                  ))
                )}
              </select>
            </div>
            <button
              type="submit"
              className="btn-primary"
              disabled={invite.isPending || !inviteEmail.trim()}
            >
              {invite.isPending ? t('workspaceMembers.inviting') : t('workspaceMembers.invite')}
            </button>
          </form>
          <p className="hint mt-3">{t('workspaceMembers.inviteHint')}</p>
          {invited && !invite.error ? (
            <p role="status" className="mt-2 text-sm text-success-700 dark:text-success-400">
              {t('workspaceMembers.inviteSuccess', { email: invited })}
            </p>
          ) : null}
          {invite.error && (
            <PlanLimitNotice error={invite.error} workspaceId={wsId} className="mt-3" />
          )}
        </div>
      )}

      {/* ────────── list */}
      <section>
        <header className="mb-3 flex items-baseline justify-between">
          <h2 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('workspaceMembers.allMembers')}</h2>
          <span className="hint">{t('workspaceMembers.total', { count: members.data?.length ?? 0 })}</span>
        </header>
        {members.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
        {members.error && <p className="error">{errorMessage(members.error)}</p>}

        {members.data && members.data.length > 0 && (
          <div className="card p-0 overflow-hidden">
            <div className="overflow-x-auto table-scroll">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 dark:text-ink-400">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('workspaceMembers.colUser')}</th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="workspace.memberRole">{t('workspaceMembers.colRole')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="workspace.memberStatus">{t('workspaceMembers.colStatus')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium">{t('workspaceMembers.colJoined')}</th>
                  {isAdmin && (
                    <th className="px-4 py-2 text-right font-medium">{t('workspaceMembers.colAction')}</th>
                  )}
                </tr>
              </thead>
              <tbody>
                {paginate(members.data, page).map((m) => {
                  const isMe = m.user_id === me?.id;
                  const isLastAdmin =
                    ADMIN_WORKSPACE_ROLES.has(m.role) && adminCount <= 1;
                  return (
                    <MemberRow
                      key={m.user_id}
                      m={m}
                      isMe={isMe}
                      isLastAdmin={isLastAdmin}
                      isAdmin={isAdmin}
                      customRoles={customRoles.data ?? []}
                      onChangeRole={(body, role) => {
                        // Lowering your own admin role cannot be undone by yourself.
                        if (isMe && ADMIN_WORKSPACE_ROLES.has(m.role) && !ADMIN_WORKSPACE_ROLES.has(role)) {
                          setConfirmAction({ kind: 'demote', m, body });
                        } else {
                          changeRole.mutate({ userId: m.user_id, body });
                        }
                      }}
                      onRemove={() => setConfirmAction({ kind: 'remove', m })}
                      disabled={changeRole.isPending || remove.isPending}
                    />
                  );
                })}
              </tbody>
            </table>
            </div>
          </div>
        )}
        <Pagination page={page} total={members.data?.length ?? 0} onPage={setPage} />
        {changeRole.error && (
          <p className="error mt-3">{errorMessage(changeRole.error)}</p>
        )}
        {remove.error && <p className="error mt-3">{errorMessage(remove.error)}</p>}
      </section>

      <Dialog
        open={confirmAction !== null}
        onClose={() => setConfirmAction(null)}
        size="sm"
        title={
          confirmAction?.kind === 'demote'
            ? t('workspaceMembers.demoteTitle')
            : t('workspaceMembers.removeTitle')
        }
        description={
          confirmAction?.kind === 'demote'
            ? t('workspaceMembers.demoteConfirm')
            : confirmAction
              ? t('workspaceMembers.removeConfirm', { email: confirmAction.m.email })
              : undefined
        }
      >
        <div className="flex items-center justify-end gap-2">
          <button type="button" className="btn-ghost" onClick={() => setConfirmAction(null)}>
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button type="button" className="btn-danger" onClick={runConfirmed}>
            {confirmAction?.kind === 'demote'
              ? t('workspaceMembers.demoteAction')
              : t('workspaceMembers.remove')}
          </button>
        </div>
      </Dialog>
    </div>
  );
}

interface MemberRowProps {
  m: MemberRead;
  isMe: boolean;
  isLastAdmin: boolean;
  isAdmin: boolean;
  /** Custom roles that can be picked besides the built-in ones. */
  customRoles: CustomRole[];
  /** `role` is the resulting base role (a custom role's `base_role`). */
  onChangeRole: (body: PatchRoleRequest, role: WorkspaceRole) => void;
  onRemove: () => void;
  disabled: boolean;
}

function MemberRow({
  m,
  isMe,
  isLastAdmin,
  isAdmin,
  customRoles,
  onChangeRole,
  onRemove,
  disabled,
}: MemberRowProps) {
  const { t } = useTranslation('admin');
  const lastAdminId = useId();
  const removeHintId = useId();
  return (
    <tr className="border-t border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-800/40">
      <td className="px-4 py-2">
        <div className="font-medium text-ink-900 dark:text-ink-50">
          {m.display_name ?? m.email}
          {isMe && <span className="ml-2 text-xs text-ink-500">{t('workspaceMembers.you')}</span>}
        </div>
        <div className="text-xs text-ink-500 font-mono">{m.email}</div>
      </td>
      <td className="px-4 py-2">
        {isAdmin ? (
          <select
            className="input py-1 px-2 text-sm"
            value={m.custom_role_id ? `custom:${m.custom_role_id}` : m.role}
            aria-label={t('workspaceMembers.roleAria', { member: m.display_name ?? m.email })}
            aria-describedby={isLastAdmin ? lastAdminId : undefined}
            disabled={disabled || isLastAdmin}
            title={isLastAdmin ? t('workspaceMembers.lastAdminDemote') : undefined}
            onChange={(e) => {
              const v = e.target.value;
              if (v.startsWith('custom:')) {
                const cr = customRoles.find((c) => `custom:${c.id}` === v);
                onChangeRole({ custom_role_id: v.slice('custom:'.length) }, (cr?.base_role ?? m.role) as WorkspaceRole);
              } else {
                onChangeRole({ role: v as WorkspaceRole }, v as WorkspaceRole);
              }
            }}
          >
            {customRoles.length > 0 || m.custom_role_id ? (
              <>
                <optgroup label={t('workspaceMembers.builtinRoles')}>
                  {ROLE_OPTIONS.map((r) => (
                    <option key={r} value={r}>
                      {t(ROLE_LABEL[r])}
                    </option>
                  ))}
                </optgroup>
                <optgroup label={t('workspaceMembers.customRoles')}>
                  {customRoles.map((c) => (
                    <option key={c.id} value={`custom:${c.id}`}>
                      {c.name}
                    </option>
                  ))}
                  {/* Still selectable while the custom roles load. */}
                  {m.custom_role_id && !customRoles.some((c) => c.id === m.custom_role_id) && (
                    <option value={`custom:${m.custom_role_id}`}>{m.custom_role_name ?? m.custom_role_id}</option>
                  )}
                </optgroup>
              </>
            ) : (
              ROLE_OPTIONS.map((r) => (
                <option key={r} value={r}>
                  {t(ROLE_LABEL[r])}
                </option>
              ))
            )}
          </select>
        ) : (
          <span className="font-mono text-xs">
            {m.custom_role_name ?? (m.role in ROLE_LABEL ? t(ROLE_LABEL[m.role]) : m.role)}
          </span>
        )}
        {/* Disabled controls never show their `title`; spell the reason out. */}
        {isAdmin && isLastAdmin && (
          <>
            <p id={lastAdminId} className="hint mt-1">
              {t('workspaceMembers.lastAdminDemote')}
            </p>
            <span id={removeHintId} className="sr-only">
              {t('workspaceMembers.lastAdminRemove')}
            </span>
          </>
        )}
      </td>
      <td className="px-4 py-2">
        <span className={m.is_active ? 'text-success-700 dark:text-success-400' : 'text-ink-500 dark:text-ink-400'}>
          {m.is_active ? t('workspaceMembers.active') : t('workspaceMembers.deactivated')}
        </span>
      </td>
      <td className="px-4 py-2 text-xs text-ink-500">
        {formatDate(m.created_at, 'date')}
      </td>
      {isAdmin && (
        <td className="px-4 py-2 text-right">
          <button
            className="btn-ghost text-xs"
            onClick={onRemove}
            disabled={disabled || isLastAdmin}
            aria-describedby={isLastAdmin ? removeHintId : undefined}
            title={isLastAdmin ? t('workspaceMembers.lastAdminRemove') : undefined}
          >
            {t('workspaceMembers.remove')}
          </button>
        </td>
      )}
    </tr>
  );
}
