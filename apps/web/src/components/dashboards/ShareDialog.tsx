/** Share a frozen, read-only snapshot of a dashboard behind a secret link (shown once). */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsApi } from '@/api/endpoints';
import type { DashboardShareCreated, RenderFilters } from '@/api/dashboardTypes';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { Select } from '@/components/ui/Select';
import { formatDateTime } from '@/i18n/format';

const EXPIRIES = ['7', '30', '90', 'never'] as const;

export function ShareDialog({
  open,
  dashboardId,
  filters,
  onClose,
}: {
  open: boolean;
  dashboardId: string;
  /** The filter values on screen: frozen into the snapshot. */
  filters: RenderFilters;
  onClose: () => void;
}) {
  const { t } = useTranslation('dashboards');
  const qc = useQueryClient();
  const [expiry, setExpiry] = useState<(typeof EXPIRIES)[number]>('30');
  const [created, setCreated] = useState<DashboardShareCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const list = useQuery({
    queryKey: ['dashboard-shares', dashboardId],
    queryFn: () => dashboardsApi.shares(dashboardId),
    enabled: open,
  });
  const create = useMutation({
    mutationFn: () =>
      dashboardsApi.share(dashboardId, {
        expires_in_days: expiry === 'never' ? null : Number(expiry),
        ...(Object.keys(filters).length ? { filters } : {}),
      }),
    onSuccess: (row) => {
      setCreated(row);
      setCopied(false);
      void qc.invalidateQueries({ queryKey: ['dashboard-shares', dashboardId] });
    },
  });
  const off = useMutation({
    mutationFn: (id: string) => dashboardsApi.unshare(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['dashboard-shares', dashboardId] }),
  });
  const copy = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  const disabled = list.data?.sharing_enabled === false;

  return (
    <Dialog open={open} onClose={onClose} title={<span className="inline-flex items-center gap-1.5">{t('shareDialog.title')} <HelpTip id="data.dashboardShare" /></span>} size="md">
      <div className="space-y-4">
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('shareDialog.intro')}</p>
        {disabled ? <p role="alert" className="text-sm text-warn-700 dark:text-warn-400">{t('shareDialog.disabled')}</p> : null}
        <div>
          <HelpLabel htmlFor="ds-expiry" help="data.dashboardExpiry">
            {t('shareDialog.expiry')}
          </HelpLabel>
          <Select
            id="ds-expiry"
            value={expiry}
            onChange={(v) => setExpiry(v as (typeof EXPIRIES)[number])}
            options={EXPIRIES.map((e) => ({ value: e, label: t(`shareDialog.${e === 'never' ? 'never' : `days${e}`}` as 'shareDialog.never') }))}
          />
        </div>
        <Button onClick={() => create.mutate()} disabled={create.isPending || disabled}>
          {t('shareDialog.create')}
        </Button>
        {create.isError ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(create.error)}
          </p>
        ) : null}
        {created ? (
          <div role="status" className="space-y-2 rounded-lg bg-success-50 p-3 text-sm dark:bg-success-500/15">
            <p>{t('shareDialog.created')}</p>
            <input readOnly aria-label={t('shareDialog.copy')} value={created.url} className="w-full rounded border border-ink-300 bg-white px-2 py-1 font-mono text-xs dark:border-ink-600 dark:bg-ink-900" onFocus={(e) => e.currentTarget.select()} />
            <Button variant="secondary" onClick={() => void copy()}>
              {copied ? t('shareDialog.copied') : t('shareDialog.copy')}
            </Button>
          </div>
        ) : null}
        <div>
          <h3 className="inline-flex items-center gap-1 text-sm font-medium">
            {t('shareDialog.active')} <HelpTip id="data.dashboardLinks" />
          </h3>
          {list.data && list.data.items.length === 0 ? <p className="mt-1 text-sm text-ink-500">{t('shareDialog.none')}</p> : null}
          <ul className="mt-1 divide-y divide-ink-100 dark:divide-ink-800">
            {(list.data?.items ?? []).map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <span>
                  {t('shareDialog.version', { version: s.version })} ·{' '}
                  {s.expires_at ? t('shareDialog.expires', { date: formatDateTime(s.expires_at) }) : t('shareDialog.noExpiry')}
                </span>
                <Button variant="secondary" onClick={() => off.mutate(s.id)} disabled={off.isPending}>
                  {t('shareDialog.turnOff')}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Dialog>
  );
}
