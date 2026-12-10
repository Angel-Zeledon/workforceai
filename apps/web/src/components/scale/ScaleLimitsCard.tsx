/** Settings: what large datasets may hold here and which engines this server has. */

import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { scaleApi, scaleKeys } from '@/api/scale';
import { Card } from '@/components/ui/Card';
import { formatBytes, formatInteger } from '@/i18n/format';

export function ScaleLimitsCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const q = useQuery({
    queryKey: scaleKeys.limits(wsId),
    queryFn: () => scaleApi.limits(wsId),
    enabled: !!wsId,
    retry: false,
  });
  if (!q.data) return null;
  const d = q.data;
  return (
    <Card header={t('scaleLimits.title')}>
      <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
        <Row k={t('scaleLimits.maxRows')} v={formatInteger(d.max_rows)} />
        <Row k={t('scaleLimits.maxBatchRows')} v={formatInteger(d.max_batch_rows)} />
        <Row k={t('scaleLimits.sampleRows')} v={formatInteger(d.automl_sample_rows)} />
        <Row k={t('scaleLimits.memory')} v={formatBytes(d.memory_budget_bytes)} />
      </dl>
      <ul className="mt-3 flex flex-wrap gap-2 text-xs" aria-label={t('scaleLimits.engines')}>
        {d.engines.map((e) => (
          <li
            key={e.name}
            className="rounded-full border border-ink-200 px-2 py-0.5 dark:border-ink-700"
            data-state={e.available ? 'on' : 'off'}
          >
            <span data-i18n-ignore>{e.name}</span>: {e.available ? t('scaleLimits.installed') : t('scaleLimits.notInstalled')}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-500 dark:text-ink-400">{k}</dt>
      <dd className="font-medium">{v}</dd>
    </div>
  );
}
