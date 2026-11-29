/**
 * One model's chart of one kind: fetched through the shared request queue,
 * with the reason in one line when the chart cannot be made.
 */
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { RotateCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { runsApi } from '@/api/endpoints';
import type { PlotEnvelope } from '@/api/types';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { plotTitleKey } from '@/pages/plotTitles';
import { queueChartRequest } from './chartQueue';

export function trialChartKey(runId: string, trialId: string, kind: string) {
  // Same key as the model page's own chart, so a chart is fetched once.
  return ['runs', runId, 'trials', trialId, 'plots', kind] as const;
}

export function useKindTitle() {
  const { t } = useTranslation('runs');
  return (kind: string) => {
    const key = plotTitleKey(kind);
    return key ? t(key) : kind;
  };
}

export function TrialChart({
  runId,
  trialId,
  kind,
  model,
  enabled = true,
  render = true,
  height = 260,
  hideToolbar = true,
}: {
  runId: string;
  trialId: string;
  kind: string;
  /** Display name of the model, for the chart's accessible name. */
  model: string;
  /** Start fetching (the card was seen). */
  enabled?: boolean;
  /** Draw the figure (off while the card is far off screen, to free memory). */
  render?: boolean;
  height?: number;
  hideToolbar?: boolean;
}) {
  const { t } = useTranslation('runs');
  const kindTitle = useKindTitle()(kind);
  const q = useQuery<PlotEnvelope, Error>({
    queryKey: trialChartKey(runId, trialId, kind),
    queryFn: () => queueChartRequest(() => runsApi.trialPlot(runId, trialId, kind)),
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
  });
  // The card has its own title: drop the one inside the figure.
  const figure = useMemo(() => {
    if (!q.data?.figure) return q.data?.figure;
    const layout = { ...(q.data.figure.layout ?? {}) };
    delete (layout as Record<string, unknown>).title;
    return { ...q.data.figure, layout };
  }, [q.data]);

  if (q.isError) {
    const why = errorMessage(q.error);
    return (
      <div
        role="status"
        className="flex items-start gap-2 rounded-lg bg-ink-50 px-3 py-2.5 text-[12.5px] text-ink-600 dark:bg-ink-800/60 dark:text-ink-300"
        style={{ minHeight: 64 }}
      >
        <span className="line-clamp-2 min-w-0 flex-1" title={why}>
          {t('charts.cannotMake', { reason: why })}
        </span>
        <button
          type="button"
          onClick={() => void q.refetch()}
          aria-label={t('charts.retryAria', { model })}
          className="shrink-0 rounded p-1 text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50"
        >
          <RotateCw className="h-3.5 w-3.5" />
        </button>
      </div>
    );
  }
  if (!enabled || (!render && q.data) || (!q.data && !q.isLoading && !q.isFetching)) {
    return <div style={{ height }} aria-hidden />;
  }
  return (
    <PlotlyFigure
      figure={figure}
      loading={q.isLoading || q.isFetching}
      height={height}
      hideToolbar={hideToolbar}
      showDataTable={false}
      ariaLabel={t('charts.figureAria', { chart: kindTitle, model })}
    />
  );
}
