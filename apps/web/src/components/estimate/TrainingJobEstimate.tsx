/**
 * Training job form: the most the job can use, from what it asks for. Every
 * node is counted for the whole timeout, so this is a ceiling (a job that ends
 * early costs less), priced with the workspace's own prices when set.
 */
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Gauge } from 'lucide-react';
import { costsApi, formatMoney } from '@/api/costs';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatFixed } from '@/i18n/format';
import { settingsPath } from '@/nav/settingsSections';
import { jobCeiling, positiveNumber, priceFor } from './estimate.helpers';

export interface TrainingJobEstimateProps {
  workspaceId: string;
  nodes: string;
  gpuCount: string;
  cpu: string;
  memoryGb: string;
  timeoutMinutes: string;
}

export function TrainingJobEstimate({ workspaceId, nodes, gpuCount, cpu, memoryGb, timeoutMinutes }: TrainingJobEstimateProps) {
  const { t } = useTranslation('training');
  const prices = useQuery({
    queryKey: ['costs', workspaceId, 'prices'],
    queryFn: () => costsApi.prices(workspaceId),
    enabled: !!workspaceId,
    retry: false,
  });
  const timeout = positiveNumber(timeoutMinutes);
  const price = priceFor(prices.data?.prices, ['agent', 'default']);
  const ceiling = timeout
    ? jobCeiling(
        {
          nodes: positiveNumber(nodes) ?? 1,
          gpuCount: Number(gpuCount) || 0,
          cpu: positiveNumber(cpu),
          memoryGb: positiveNumber(memoryGb),
          timeoutMinutes: timeout,
        },
        price,
      )
    : null;
  return (
    <section
      aria-labelledby="tj-estimate"
      className="rounded-lg border border-ink-200 bg-ink-50/60 p-3 text-sm dark:border-ink-800 dark:bg-ink-900/40"
      data-testid="training-estimate"
    >
      <h3 id="tj-estimate" className="flex items-center gap-1.5 font-semibold text-ink-900 dark:text-ink-50">
        <Gauge className="h-4 w-4 text-ink-500" aria-hidden />
        <WithHelp id="training.estimate">{t('estimate.title')}</WithHelp>
      </h3>
      {!ceiling ? (
        <p className="mt-1 text-ink-500 dark:text-ink-400">{t('estimate.needTimeout')}</p>
      ) : (
        <div className="mt-1 space-y-1 text-ink-800 dark:text-ink-100" aria-live="polite">
          <p>
            {t('estimate.upTo', { gpu: formatFixed(ceiling.gpuHours, 1), cpu: formatFixed(ceiling.cpuHours, 1) })}
          </p>
          <p className="flex flex-wrap items-center gap-1">
            {ceiling.cost != null && ceiling.currency ? (
              <strong>{t('estimate.cost', { cost: formatMoney(ceiling.cost, ceiling.currency) })}</strong>
            ) : (
              <span>
                {t('estimate.noPrices')}{' '}
                <Link className="text-accent-700 hover:underline dark:text-accent-300" to={settingsPath(workspaceId, 'costs')}>
                  {t('estimate.setPrices')}
                </Link>
              </span>
            )}
            <HelpTip id="training.estimateCost" />
          </p>
          <p className="text-xs text-ink-500 dark:text-ink-400">{t('estimate.ceilingNote')}</p>
        </div>
      )}
    </section>
  );
}
