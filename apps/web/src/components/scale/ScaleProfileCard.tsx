/** Column statistics of a large copy, computed piece by piece on the server. */

import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { scaleApi, type ScaleColumnStats } from '@/api/scale';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatDecimal, formatInteger } from '@/i18n/format';

function range(c: ScaleColumnStats): string {
  if (c.min == null && c.max == null) return '-';
  const f = (v: unknown) => (typeof v === 'number' ? formatDecimal(v, 3) : String(v ?? '-'));
  return `${f(c.min)} - ${f(c.max)}`;
}

export function ScaleProfileCard({ datasetId }: { datasetId: string }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const key = ['scale', 'profile', datasetId];
  const q = useQuery({
    queryKey: key,
    queryFn: () => scaleApi.profile(datasetId),
    enabled: open,
    retry: false,
  });
  const refresh = async () => {
    const fresh = await scaleApi.profile(datasetId, true);
    qc.setQueryData(key, fresh);
  };
  return (
    <div className="space-y-2" data-testid="scale-profile">
      <div className="flex items-center gap-2">
        <Button onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? t('scale.profile.hide') : t('scale.profile.show')}
        </Button>
        <HelpTip id="data.scaleProfile" />
        {open && q.data ? (
          <Button onClick={() => void refresh()}>{t('scale.profile.refresh')}</Button>
        ) : null}
      </div>
      {open && q.isPending ? <p role="status">{t('scale.profile.loading')}</p> : null}
      {open && q.error ? (
        <p role="alert" className="text-red-600 dark:text-red-400">
          {errorMessage(q.error)}
        </p>
      ) : null}
      {open && q.data ? (
        <div className="overflow-x-auto">
          <p className="mb-1 text-xs text-ink-500">
            {t('scale.profile.summary', {
              rows: formatInteger(q.data.rows),
              partitions: formatInteger(q.data.partitions),
            })}
            {q.data.cached ? ` ${t('scale.profile.cached')}` : ''}
          </p>
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="text-ink-500">
                <th className="pr-3">{t('scale.profile.column')}</th>
                <th className="pr-3">{t('scale.profile.type')}</th>
                <th className="pr-3">
                  <WithHelp id="data.scaleProfileMissing">{t('scale.profile.missing')}</WithHelp>
                </th>
                <th className="pr-3">
                  <WithHelp id="data.scaleProfileDistinct">{t('scale.profile.distinct')}</WithHelp>
                </th>
                <th className="pr-3">{t('scale.profile.range')}</th>
                <th>{t('scale.profile.mean')}</th>
              </tr>
            </thead>
            <tbody>
              {q.data.columns.map((c) => (
                <tr key={c.name} className="border-t border-ink-100 dark:border-ink-800">
                  <td className="pr-3 font-mono" data-i18n-ignore>
                    {c.name}
                  </td>
                  <td className="pr-3">{t(`scale.profile.types.${c.type}`)}</td>
                  <td className="pr-3">{formatDecimal(c.missing_pct, 1)}%</td>
                  <td className="pr-3">
                    {c.distinct_exact ? '' : '~'}
                    {formatInteger(c.distinct)}
                  </td>
                  <td className="pr-3">{range(c)}</td>
                  <td>{c.mean != null ? formatDecimal(c.mean, 3) : '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
