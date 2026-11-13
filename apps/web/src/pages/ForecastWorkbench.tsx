/**
 * Forecast Workbench — `/runs/:runId/forecast`.
 *
 * Time-series-specific dashboard for a fitted forecasting run. Shows:
 *  - Forecast vs. actual with optional CI band.
 *  - Trend / seasonal / residual decomposition.
 *  - Residual diagnostics (4-panel).
 *  - ACF + PACF of the training series.
 *
 * All charts come from `/api/v1/runs/:runId/plots/:kind`.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';

import { plotsApi, runsApi } from '../api/endpoints';
import { PlotlyFigure } from '../components/PlotlyFigure';
import type { PlotEnvelope } from '../api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';

function usePlot(runId: string, kind: string) {
  return useQuery<PlotEnvelope, Error>({
    queryKey: ['runs', runId, 'plots', kind],
    queryFn: () => plotsApi.forRun(runId, kind),
    enabled: !!runId,
    staleTime: 60_000,
  });
}

export function ForecastWorkbench() {
  const { t } = useTranslation('runs');
  const { runId = '' } = useParams<{ runId: string }>();
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
  });

  const [tab, setTab] = useState<'forecast' | 'decomposition' | 'residuals' | 'acf'>('forecast');
  const forecast = usePlot(runId, 'forecast');
  const decomposition = usePlot(runId, 'decomposition');
  const residuals = usePlot(runId, 'residual_diagnostics');
  const acf = usePlot(runId, 'acf');
  const pacf = usePlot(runId, 'pacf');

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('forecastWorkbench.title')}
        subtitle={
          run.data?.status === 'succeeded'
            ? t('forecastWorkbench.subtitle')
            : t('forecastWorkbench.awaiting')
        }
        breadcrumb={
          <nav>
            <Link to={`/runs/${runId}`} className="hover:text-ink-900 dark:hover:text-ink-50">
              {t('forecastWorkbench.runCrumb', { id: runId.slice(0, 8) })}
            </Link>{' '}
            / {t('forecastWorkbench.title')}
          </nav>
        }
      />

      <Tabs
        aria-label={t('forecastWorkbench.tabsAria')}
        value={tab}
        onChange={setTab}
        tabs={[
          { value: 'forecast', label: t('forecastWorkbench.tabs.forecast') },
          { value: 'decomposition', label: t('forecastWorkbench.tabs.decomposition') },
          { value: 'residuals', label: t('forecastWorkbench.tabs.residuals') },
          { value: 'acf', label: t('forecastWorkbench.tabs.acf') },
        ]}
      >
        {tab === 'forecast' && (
          <>
      <PlotlyFigure
        figure={forecast.data?.figure}
        loading={forecast.isLoading}
        error={forecast.error ?? undefined}
        onRetry={() => forecast.refetch()}
        title={t('forecastWorkbench.forecastTitle')}
        caption={t('forecastWorkbench.forecastCaption')}
        height={420}
      />
          </>
        )}
        {tab === 'decomposition' && (
          <>
      <PlotlyFigure
        figure={decomposition.data?.figure}
        loading={decomposition.isLoading}
        error={decomposition.error ?? undefined}
        onRetry={() => decomposition.refetch()}
        title={t('forecastWorkbench.decompositionTitle')}
        height={620}
      />
          </>
        )}
        {tab === 'residuals' && (
          <>
      <PlotlyFigure
        figure={residuals.data?.figure}
        loading={residuals.isLoading}
        error={residuals.error ?? undefined}
        onRetry={() => residuals.refetch()}
        title={t('forecastWorkbench.residualsTitle')}
        height={560}
      />
          </>
        )}
        {tab === 'acf' && (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <PlotlyFigure
          figure={acf.data?.figure}
          loading={acf.isLoading}
          error={acf.error ?? undefined}
          onRetry={() => acf.refetch()}
          title={t('forecastWorkbench.acfTitle')}
        />
        <PlotlyFigure
          figure={pacf.data?.figure}
          loading={pacf.isLoading}
          error={pacf.error ?? undefined}
          onRetry={() => pacf.refetch()}
          title={t('forecastWorkbench.pacfTitle')}
        />
          </div>
        )}
      </Tabs>
    </div>
  );
}
