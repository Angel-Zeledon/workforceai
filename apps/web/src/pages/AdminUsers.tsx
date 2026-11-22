/**
 * Platform admin hub (`/admin/users`, superuser-only) with URL tabs
 * `users` (default) / `audit` / `queues`; the Users panel lists every user.
 *
 * Lists every user with workspace count + active/superuser flags.
 * Toggle is_superuser / is_active inline.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { adminApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { BackupRestoreCard } from '@/components/BackupRestoreCard';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { useUrlTab } from '@/nav/useUrlTab';
import { AuditLogPanel } from '@/pages/AuditLogViewer';
import { QueuePanel } from '@/pages/QueueAdmin';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { EMPTY_VALUE, formatDate, formatInteger } from '@/i18n/format';

function UsersPanel() {
  const { t } = useTranslation('admin');
  const me = useAuthStore((s) => s.user);
  const [rawPage, setPage] = useState(0);
  const qc = useQueryClient();
  const { data, isPending, error } = useQuery({
    queryKey: ['admin', 'users'],
    queryFn: () => adminApi.listUsers({ limit: 200 }),
  });
  const page = clampPage(rawPage, data?.items.length ?? 0);

  const patch = useMutation({
    mutationFn: (vars: {
      user_id: string;
      patch: { is_superuser?: boolean; is_active?: boolean };
    }) => adminApi.patchUser(vars.user_id, vars.patch),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'users'] }),
  });

  return (
    <div className="space-y-5">
      <p className="hint">{t('adminUsers.subtitle')}</p>

      {isPending ? (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      ) : error ? (
        <div className="card text-sm text-danger-700 dark:text-danger-400">{t('adminUsers.loadError')}</div>
      ) : (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('adminUsers.colUser')}</th>
                <th className="px-4 py-2 text-right font-medium">{t('adminUsers.colWorkspaces')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('adminUsers.colJoined')}</th>
                <th className="px-4 py-2 text-center font-medium">{t('adminUsers.colActive')}</th>
                <th className="px-4 py-2 text-center font-medium">{t('adminUsers.colSuperuser')}</th>
              </tr>
            </thead>
            <tbody>
              {paginate(data?.items ?? [], page).map((u) => {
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
                        onChange={(e) =>
                          patch.mutate({
                            user_id: u.id,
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
                        disabled={patch.isPending}
                        onChange={(e) =>
                          patch.mutate({
                            user_id: u.id,
                            patch: { is_superuser: e.target.checked },
                          })
                        }
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
          <Pagination
            page={page}
            total={data?.items.length ?? 0}
            onPage={setPage}
            className="border-t border-ink-200 dark:border-ink-800 px-4 py-2"
          />
        </div>
      )}

      <BackupRestoreCard />

      {patch.error && (
        <p className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(patch.error)}</p>
      )}
    </div>
  );
}

/** Tab ids (`?tab=`): `users` (default), `audit`, `queues`. */
export function AdminUsers() {
  const { t } = useTranslation('admin');
  const me = useAuthStore((s) => s.user);
  const tab = useUrlTab({
    tabs: [
      { value: 'users', label: t('hub.tabs.users') },
      { value: 'audit', label: t('hub.tabs.audit') },
      { value: 'queues', label: t('hub.tabs.queues') },
    ],
    'aria-label': t('hub.tabs.label'),
  });

  if (!me?.is_superuser) {
    return (
      <div className="card">
        <p className="error">{t('adminUsers.forbidden')}</p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader title={t('hub.title')} meta={t('hub.subtitle')} tabs={<Tabs {...tab.tabsProps} />} />
      <div {...tab.panelProps}>
        {tab.value === 'audit' ? <AuditLogPanel /> : tab.value === 'queues' ? <QueuePanel /> : <UsersPanel />}
      </div>
    </div>
  );
}
