/**
 * Platform admin hub (`/admin/users`, superuser-only) with URL tabs
 * `users` (default) / `audit` / `queues`; the Users panel lists every user.
 *
 * Lists every user with workspace count + active/superuser flags.
 * Toggle is_superuser / is_active inline.
 */

import { useEffect, useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { adminApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { BackupRestoreCard } from '@/components/BackupRestoreCard';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { StatusIncidentsPanel } from '@/pages/StatusIncidentsAdmin';
import { useUrlTab } from '@/nav/useUrlTab';
import { AuditLogPanel } from '@/pages/AuditLogViewer';
import { QueuePanel } from '@/pages/QueueAdmin';
import { Pagination } from '@/components/ui/Pagination';
import { NotFound } from '@/pages/NotFound';
import { Search } from 'lucide-react';
import { EMPTY_VALUE, formatDate, formatInteger } from '@/i18n/format';
import { WithHelp } from '@/components/ui/HelpTip';
import { ConfirmDialog } from '@/components/ConfirmDialog';

const USERS_PAGE_SIZE = 20;

function UsersPanel() {
  const { t } = useTranslation('admin');
  const me = useAuthStore((s) => s.user);
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState('');
  const [q, setQ] = useState('');
  // Search runs on the server, after a pause in typing.
  useEffect(() => {
    const id = window.setTimeout(() => {
      setQ((prev) => (prev === search.trim() ? prev : search.trim()));
    }, 300);
    return () => window.clearTimeout(id);
  }, [search]);
  useEffect(() => setPage(0), [q]);
  const qc = useQueryClient();
  const { data, isPending, error } = useQuery({
    queryKey: ['admin', 'users', q, page],
    queryFn: () =>
      adminApi.listUsers({ limit: USERS_PAGE_SIZE, offset: page * USERS_PAGE_SIZE, q: q || undefined }),
    placeholderData: keepPreviousData,
  });
  const total = data?.total ?? data?.items.length ?? 0;
  // A role/status change waits here until the admin confirms it.
  const [pending, setPending] = useState<{
    user_id: string;
    email: string;
    patch: { is_superuser?: boolean; is_active?: boolean };
  } | null>(null);

  const patch = useMutation({
    mutationFn: (vars: {
      user_id: string;
      patch: { is_superuser?: boolean; is_active?: boolean };
    }) => adminApi.patchUser(vars.user_id, vars.patch),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'users'] }),
    onSettled: () => setPending(null),
  });
  // Two-step verification reset for someone who lost their phone or key.
  const [resetting, setResetting] = useState<{ id: string; email: string } | null>(null);
  const [resetNote, setResetNote] = useState<string | null>(null);
  const resetMfa = useMutation({
    mutationFn: (u: { id: string; email: string }) => adminApi.resetMfa(u.id),
    onSuccess: (r, u) => {
      setResetting(null);
      setResetNote(t('adminUsers.mfaResetDone', { email: u.email, count: r.removed_factors }));
    },
  });
  const pendingKey = pending
    ? pending.patch.is_superuser !== undefined
      ? pending.patch.is_superuser
        ? 'confirmPromote'
        : 'confirmDemote'
      : pending.patch.is_active
        ? 'confirmActivate'
        : 'confirmDeactivate'
    : null;

  return (
    <div className="space-y-5">
      <p className="hint">{t('adminUsers.subtitle')}</p>

      <label className="relative block max-w-sm">
        <span className="sr-only">{t('adminUsers.search')}</span>
        <Search
          size={14}
          aria-hidden
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-400"
        />
        <input
          type="search"
          className="input w-full pl-9"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t('adminUsers.searchPlaceholder')}
        />
      </label>

      {patch.error && (
        <p className="error" role="alert">
          {errorMessage(patch.error)}
        </p>
      )}
      {resetNote && (
        <p role="status" className="text-sm text-ink-600 dark:text-ink-300">
          {resetNote}
        </p>
      )}
      {pending && pendingKey && (
        <div role="alertdialog" aria-label={t(`adminUsers.${pendingKey}`, { email: pending.email })} className="card space-y-3">
          <p className="text-sm text-ink-800 dark:text-ink-100">{t(`adminUsers.${pendingKey}`, { email: pending.email })}</p>
          <div className="flex flex-wrap gap-2">
            <button
              className="btn-primary"
              disabled={patch.isPending}
              onClick={() => patch.mutate({ user_id: pending.user_id, patch: pending.patch })}
            >
              {t('adminUsers.confirm')}
            </button>
            <button className="btn-secondary" onClick={() => setPending(null)}>
              {t('adminUsers.cancel')}
            </button>
          </div>
        </div>
      )}

      {isPending ? (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      ) : error ? (
        <div className="card text-sm text-danger-700 dark:text-danger-400">{t('adminUsers.loadError')}</div>
      ) : (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto table-scroll">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('adminUsers.colUser')}</th>
                <th className="px-4 py-2 text-right font-medium">{t('adminUsers.colWorkspaces')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('adminUsers.colJoined')}</th>
                <th className="px-4 py-2 text-center font-medium"><WithHelp id="workspace.userActive">{t('adminUsers.colActive')}</WithHelp></th>
                <th className="px-4 py-2 text-center font-medium"><WithHelp id="workspace.superuser">{t('adminUsers.colSuperuser')}</WithHelp></th>
                <th className="px-4 py-2 text-right font-medium">{t('adminUsers.colMfa')}</th>
              </tr>
            </thead>
            <tbody>
              {(data?.items ?? []).length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center hint">
                    {q ? t('adminUsers.noMatches', { q }) : t('adminUsers.empty')}
                  </td>
                </tr>
              )}
              {(data?.items ?? []).map((u) => {
                const isMe = u.id === me?.id;
                return (
                  <tr
                    key={u.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                  >
                    <td className="px-4 py-2">
                      <div className="font-medium text-ink-900 dark:text-ink-50">
                        {u.display_name ?? u.email}
                        {isMe && (
                          <span className="ml-2 text-xs text-ink-500">{t('adminUsers.you')}</span>
                        )}
                      </div>
                      <div className="text-xs text-ink-500 font-mono">{u.email}</div>
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums text-ink-700 dark:text-ink-300">
                      {formatInteger(u.workspace_count)}
                    </td>
                    <td className="px-4 py-2 text-xs text-ink-500 whitespace-nowrap">
                      {u.created_at ? formatDate(u.created_at, 'date') : EMPTY_VALUE}
                    </td>
                    <td className="px-4 py-2 text-center">
                      <input
                        type="checkbox"
                        checked={u.is_active}
                        disabled={isMe || patch.isPending}
                        aria-label={t('adminUsers.toggleActive')}
                        onChange={(e) =>
                          setPending({
                            user_id: u.id,
                            email: u.email,
                            patch: { is_active: e.target.checked },
                          })
                        }
                        title={isMe ? t('adminUsers.cantDeactivateSelf') : t('adminUsers.toggleActive')}
                      />
                    </td>
                    <td className="px-4 py-2 text-center">
                      <input
                        type="checkbox"
                        checked={u.is_superuser}
                        disabled={isMe || patch.isPending}
                        title={isMe ? t('adminUsers.cantDemoteSelf') : t('adminUsers.toggleSuperuser')}
                        aria-label={t('adminUsers.toggleSuperuser')}
                        onChange={(e) =>
                          setPending({
                            user_id: u.id,
                            email: u.email,
                            patch: { is_superuser: e.target.checked },
                          })
                        }
                      />
                    </td>
                    <td className="px-4 py-2 text-right">
                      {!isMe && (
                        <button
                          type="button"
                          className="btn-ghost text-xs"
                          disabled={resetMfa.isPending}
                          aria-label={t('adminUsers.mfaResetAria', { email: u.email })}
                          onClick={() => {
                            resetMfa.reset();
                            setResetNote(null);
                            setResetting({ id: u.id, email: u.email });
                          }}
                        >
                          {t('adminUsers.mfaReset')}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
          <Pagination
            page={page}
            total={total}
            pageSize={USERS_PAGE_SIZE}
            onPage={setPage}
            className="border-t border-ink-200 dark:border-ink-800 px-4 py-2"
          />
        </div>
      )}

      <ConfirmDialog
        open={!!resetting}
        title={t('adminUsers.mfaResetTitle', { email: resetting?.email ?? '' })}
        body={t('adminUsers.mfaResetBody')}
        confirmLabel={t('adminUsers.mfaReset')}
        pending={resetMfa.isPending}
        error={resetMfa.error ? errorMessage(resetMfa.error) : undefined}
        onConfirm={() => resetting && resetMfa.mutate(resetting)}
        onClose={() => setResetting(null)}
      />

      <BackupRestoreCard />
    </div>
  );
}

/** Tab ids (`?tab=`): `users` (default), `audit`, `queues`, `status`. */
export function AdminUsers() {
  const { t } = useTranslation('admin');
  const me = useAuthStore((s) => s.user);
  const tab = useUrlTab({
    tabs: [
      { value: 'users', label: t('hub.tabs.users') },
      { value: 'audit', label: t('hub.tabs.audit') },
      { value: 'queues', label: t('hub.tabs.queues') },
      { value: 'status', label: t('hub.tabs.status') },
    ],
    'aria-label': t('hub.tabs.label'),
  });

  if (!me?.is_superuser) {
    // Not a platform admin: the page simply does not exist for you.
    return <NotFound />;
  }

  return (
    <div className="space-y-5">
      <PageHeader title={t('hub.title')} meta={t('hub.subtitle')} tabs={<Tabs {...tab.tabsProps} />} />
      <div {...tab.panelProps}>
        {tab.value === 'audit' ? (
          <AuditLogPanel />
        ) : tab.value === 'queues' ? (
          <QueuePanel />
        ) : tab.value === 'status' ? (
          <StatusIncidentsPanel />
        ) : (
          <UsersPanel />
        )}
      </div>
    </div>
  );
}
