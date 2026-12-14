/**
 * Workspace settings: the public-sharing switch (admins) and every active
 * public link of the workspace, each with a "Turn off" button.
 */
import { Link2, Trash2 } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { sharesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Switch } from '@/components/ui/Switch';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

export function PublicLinksCard() {
  const { ask, dialog } = useConfirmAction();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const { t: tr } = useTranslation('runs');
  const qc = useQueryClient();
  const access = useWorkspaceAccess(wsId);
  const key = ['workspaces', wsId, 'shares'];
  const list = useQuery({
    queryKey: key,
    queryFn: () => sharesApi.listForWorkspace(wsId),
    enabled: access.isAdmin,
    retry: false,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const toggle = useMutation({
    mutationFn: (on: boolean) => sharesApi.setEnabled(wsId, on),
    onSuccess: refresh,
  });
  const revoke = useMutation({ mutationFn: (id: string) => sharesApi.revoke(id), onSuccess: refresh });
  const enabled = toggle.isPending ? !!toggle.variables : list.data?.sharing_enabled !== false;

  return (
    <>
      {dialog}
    <section className="space-y-4" aria-labelledby="public-links-title">
      <SectionHeader
        id="public-links-title"
        title={t('sharing.title')}
        description={t('sharing.subtitle')}
        help={<HelpTip id="runs.publicLink" />}
      />
      {access.isLoading ? null : !access.isAdmin ? (
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('sharing.adminOnly')}</p>
      ) : (
        <>
          <div className="flex items-start justify-between gap-3 rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
            <div className="min-w-0">
              <p className="text-[13.5px] font-medium text-ink-900 dark:text-ink-50">{t('sharing.switch')}</p>
              <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('sharing.switchNote')}</p>
            </div>
            <Switch
              checked={enabled}
              disabled={toggle.isPending || list.isLoading}
              aria-label={t('sharing.switch')}
              onChange={(v) => toggle.mutate(v)}
            />
          </div>
          {toggle.error && (
            <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
              {errorMessage(toggle.error)}
            </p>
          )}
          <div className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
            <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('sharing.listTitle')}</h3>
              {list.data?.max_active != null && (
                <span className="text-[12.5px] text-ink-500 dark:text-ink-400">
                  {t('sharing.count', { count: list.data.items.length, max: list.data.max_active })}
                </span>
              )}
            </div>
            {list.isError ? (
              <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
                {t('sharing.loadFailed')}
              </p>
            ) : list.data && list.data.items.length === 0 ? (
              <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('sharing.none')}</p>
            ) : (
              <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
                {(list.data?.items ?? []).map((l) => {
                  const name = l.pipeline_name ?? t('sharing.unnamed');
                  return (
                    <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                      <div className="min-w-0 text-[13px]">
                        <div className="flex items-center gap-1.5 font-medium text-ink-900 dark:text-ink-50">
                          <Link2 aria-hidden className="h-3.5 w-3.5 shrink-0" />
                          <span className="truncate">{name}</span>
                        </div>
                        <div className="text-[12.5px] text-ink-500 dark:text-ink-400">
                          {formatDateTime(l.created_at)} ·{' '}
                          {l.expires_at ? tr('share.until', { date: formatDateTime(l.expires_at) }) : tr('share.never')}
                          {l.run_id && (
                            <>
                              {' · '}
                              <Link className="underline" to={`/runs/${l.run_id}`}>
                                {t('sharing.run')}
                              </Link>
                            </>
                          )}
                        </div>
                      </div>
                      <Button
                        icon={Trash2}
                        disabled={revoke.isPending}
                        aria-label={t('sharing.revokeAria', { name })}
                        onClick={() => ask({ kind: 'revoke', name: name, onConfirm: () => revoke.mutate(l.id) })}
                      >
                        {t('sharing.revoke')}
                      </Button>
                    </li>
                  );
                })}
              </ul>
            )}
            {revoke.error && (
              <p role="alert" className="mt-2 text-[12.5px] text-red-600 dark:text-red-400">
                {errorMessage(revoke.error)}
              </p>
            )}
          </div>
        </>
      )}
    </section>
    </>
  );
}
