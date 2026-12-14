/**
 * The run's Forecast tab (`/runs/:runId?tab=forecast`, time-series runs only).
 *
 * Time-series-specific dashboard for a fitted forecasting run. Shows:
 *  - Forecast vs. actual with optional CI band.
 *  - Trend / seasonal / residual decomposition.
 *  - Residual diagnostics (4-panel).
 *  - ACF + PACF of the training series.
 *
 * All charts come from `/api/v1/runs/:runId/plots/:kind`; each one loads when
 * its view is first shown.
 */

import { HelpTip } from '@/components/ui/HelpTip';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { plotsApi } from '@/api/endpoints';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import type { PlotEnvelope } from '@/api/types';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { useUrlState } from '@/nav/useUrlState';

function usePlot(runId: string, kind: string, enabled: boolean) {
  return useQuery<PlotEnvelope, Error>({
    queryKey: ['runs', runId, 'plots', kind],
    queryFn: () => plotsApi.forRun(runId, kind),
    enabled: !!runId && enabled,
    staleTime: 60_000,
  });
}

const VIEWS = ['forecast', 'decomposition', 'residuals', 'acf'] as const;
type View = (typeof VIEWS)[number];

export function ForecastPanel({ runId, succeeded }: { runId: string; succeeded: boolean }) {
  const { t } = useTranslation('runs');
  // In the URL: leaving the run and coming back shows the same chart.
  const { params, patch } = useUrlState();
  const view = VIEWS.find((v) => v === params.get('view')) ?? 'forecast';
  const setView = (v: View) => patch({ view: v });
  // Plots exist only once the run has fitted a model.
  const forecast = usePlot(runId, 'forecast', succeeded && view === 'forecast');
  const decomposition = usePlot(runId, 'decomposition', succeeded && view === 'decomposition');
  const residuals = usePlot(runId, 'residual_diagnostics', succeeded && view === 'residuals');
  const acf = usePlot(runId, 'acf', succeeded && view === 'acf');
  const pacf = usePlot(runId, 'pacf', succeeded && view === 'acf');

  if (!succeeded) {
    return (
      <div className="rounded-xl border border-dashed border-ink-300 px-6 py-8 text-center text-sm text-ink-500 dark:border-ink-700 dark:text-ink-400">
        {t('forecastWorkbench.awaiting')}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('forecastWorkbench.subtitle')}</p>
        <SegmentedControl
          aria-label={t('forecastWorkbench.tabsAria')}
          className="w-fit max-w-full overflow-x-auto"
          buttonClassName="shrink-0 whitespace-nowrap"
          value={view}
          onChange={setView}
          options={[
            { value: 'forecast', label: t('forecastWorkbench.tabs.forecast') },
            { value: 'decomposition', label: t('forecastWorkbench.tabs.decomposition') },
            { value: 'residuals', label: t('forecastWorkbench.tabs.residuals') },
            { value: 'acf', label: t('forecastWorkbench.tabs.acf') },
          ]}
        />
      </div>
      {view === 'forecast' && (
        <PlotlyFigure
          figure={forecast.data?.figure}
          loading={forecast.isLoading}
          error={forecast.error ?? undefined}
          onRetry={() => forecast.refetch()}
          title={t('forecastWorkbench.forecastTitle')}
          titleHelp={<HelpTip id="analysis.fcHoldout" />}
          caption={t('forecastWorkbench.forecastCaption')}
          height={420}
        />
      )}
      {view === 'decomposition' && (
        <PlotlyFigure
          figure={decomposition.data?.figure}
          loading={decomposition.isLoading}
          error={decomposition.error ?? undefined}
          onRetry={() => decomposition.refetch()}
          title={t('forecastWorkbench.decompositionTitle')}
          titleHelp={<HelpTip id="analysis.fcDecomposition" />}
          height={620}
        />
      )}
      {view === 'residuals' && (
        <PlotlyFigure
          figure={residuals.data?.figure}
          loading={residuals.isLoading}
          error={residuals.error ?? undefined}
          onRetry={() => residuals.refetch()}
          title={t('forecastWorkbench.residualsTitle')}
          titleHelp={<HelpTip id="analysis.fcResiduals" />}
          height={560}
        />
      )}
      {view === 'acf' && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <PlotlyFigure
            figure={acf.data?.figure}
            loading={acf.isLoading}
            error={acf.error ?? undefined}
            onRetry={() => acf.refetch()}
            title={t('forecastWorkbench.acfTitle')}
          titleHelp={<HelpTip id="analysis.fcAcf" />}
          />
          <PlotlyFigure
            figure={pacf.data?.figure}
            loading={pacf.isLoading}
            error={pacf.error ?? undefined}
            onRetry={() => pacf.refetch()}
            title={t('forecastWorkbench.pacfTitle')}
          titleHelp={<HelpTip id="analysis.fcPacf" />}
          />
        </div>
      )}
    </div>
  );
}
