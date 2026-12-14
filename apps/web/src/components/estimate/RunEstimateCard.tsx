/**
 * Before launching a run: how long it will probably take (a range, from this
 * workspace's finished runs, or a rough guess when there are none) and what
 * that costs at the workspace's own prices. Read only; never blocks the launch.
 */
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Timer } from 'lucide-react';
import { costsApi, formatMoney } from '@/api/costs';
import { errorMessage } from '@/api/errors';
import { runInsightsApi } from '@/api/runInsights';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { settingsPath } from '@/nav/settingsSections';
import { formatDuration, formatInteger } from '@/i18n/format';
import { priceFor, serverCost } from './estimate.helpers';

export interface RunEstimateCardProps {
  workspaceId: string;
  task: string;
  rows: number | null | undefined;
  cols: number | null | undefined;
  /** What the run does: `compare` by default. */
  kinds?: string[];
  nModels?: number;
  className?: string;
}

/** Wait before asking again while the form is still changing. */
function useDebounced<T>(value: T, ms = 400): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(id);
  }, [value, ms]);
  return v;
}

export function RunEstimateCard({ workspaceId, task, rows, cols, kinds = ['compare'], nModels, className = '' }: RunEstimateCardProps) {
  const { t } = useTranslation('runs');
  const key = JSON.stringify([workspaceId, task, rows, cols, kinds, nModels]);
  const settled = useDebounced(key);
  const ready = !!workspaceId && !!rows && rows > 0 && !!cols && cols > 0;
  const est = useQuery({
    queryKey: ['run-estimate', settled],
    queryFn: () =>
      runInsightsApi.estimate({
        workspace_id: workspaceId,
        task,
        n_rows: Math.round(rows as number),
        n_cols: Math.round(cols as number),
        models: kinds,
        ...(nModels ? { n_models: nModels } : {}),
      }),
    enabled: ready && settled === key,
    retry: false,
  });
  const prices = useQuery({
    queryKey: ['costs', workspaceId, 'prices'],
    queryFn: () => costsApi.prices(workspaceId),
    enabled: !!workspaceId,
    retry: false,
  });
  const price = priceFor(prices.data?.prices, ['server', 'default']);

  return (
    <section
      aria-labelledby="run-estimate-title"
      className={`rounded-xl border border-ink-200 bg-white p-4 dark:border-ink-800 dark:bg-ink-900 ${className}`}
      data-testid="run-estimate"
    >
      <h2 id="run-estimate-title" className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        <Timer className="h-4 w-4 text-ink-500" aria-hidden />
        <WithHelp id="runs.estimate">{t('estimate.title')}</WithHelp>
      </h2>
      {!ready ? (
        <p className="mt-1 text-sm text-ink-500 dark:text-ink-400">{t('estimate.needData')}</p>
      ) : est.isError ? (
        <p role="status" className="mt-1 text-sm text-ink-600 dark:text-ink-300">
          {t('estimate.unavailable')} <span className="text-ink-500">{errorMessage(est.error)}</span>
        </p>
      ) : est.data ? (
        <div className="mt-2 space-y-1 text-sm text-ink-800 dark:text-ink-100" aria-live="polite">
          <p>
            <span className="flex flex-wrap items-center gap-1">
              <span className="text-ink-500 dark:text-ink-400">{t('estimate.time')}</span>
              <strong>{t('estimate.range', { low: formatDuration(est.data.low * 1000), high: formatDuration(est.data.high * 1000) })}</strong>
              <span className="text-ink-500 dark:text-ink-400">
                {t('estimate.expected', { value: formatDuration(est.data.expected * 1000) })}
              </span>
              <HelpTip id="runs.estimateRange" />
            </span>
          </p>
          <p className="flex flex-wrap items-center gap-1">
            <span className="text-ink-500 dark:text-ink-400">{t('estimate.cost')}</span>
            {price ? (
              <strong>
                {t('estimate.range', {
                  low: formatMoney(serverCost(est.data.low, price), price.currency),
                  high: formatMoney(serverCost(est.data.high, price), price.currency),
                })}
              </strong>
            ) : (
              <span className="text-ink-600 dark:text-ink-300">
                {t('estimate.noPrices')}{' '}
                <Link className="text-accent-700 hover:underline dark:text-accent-300" to={settingsPath(workspaceId, 'costs')}>
                  {t('estimate.setPrices')}
                </Link>
              </span>
            )}
            <HelpTip id="runs.estimateCost" />
          </p>
          <p className="text-xs text-ink-500 dark:text-ink-400">
            {est.data.basis === 'history'
              ? t('estimate.basisHistory', { n: formatInteger(est.data.n_samples) })
              : t('estimate.basisHeuristic')}
          </p>
        </div>
      ) : (
        <p className="mt-1 text-sm text-ink-500 dark:text-ink-400">{t('estimate.loading')}</p>
      )}
    </section>
  );
}
