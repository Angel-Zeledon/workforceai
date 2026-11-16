/**
 * Trial comparison — `/runs/:runId/compare?a=<trialId>&b=<trialId>`.
 *
 * Side-by-side view of two trials from the same run:
 *   [breadcrumb back to run]
 *   [headers: Trial A vs Trial B + per-trial Open buttons]
 *   [Metrics diff table — each metric row, who wins highlighted]
 *   [Pipeline diagrams stacked side-by-side]
 *   [Plots overlay — confusion matrix + ROC for both trials]
 *
 * The whole route is read-only — promote/notes happen on the per-trial
 * detail page. This is a "spot the difference" surface, nothing more.
 */

import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { describeApi, runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { BackButton } from '@/components/BackButton';
import { PipelineDiagram } from '@/components/PipelineDiagram';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import type { TaskType } from '@/api/types';
import { Tabs } from '@/components/ui/Tabs';
import { PageHeader } from '@/components/ui/PageHeader';
import { EMPTY_VALUE, formatFixed } from '@/i18n/format';

const ASCENDING_METRICS = new Set(['MAE', 'MSE', 'RMSE', 'RMSLE', 'MAPE', 'TT (Sec)']);

const SIDE_BY_SIDE_PLOTS: Record<string, string[]> = {
  classification: ['confusion_matrix', 'roc_curve', 'pr_curve'],
  regression: ['prediction_error', 'residuals'],
  clustering: ['silhouette_plot'],
  anomaly: ['score_distribution'],
};

export function TrialCompare() {
  const { t } = useTranslation('runs');
  const { runId = '' } = useParams<{ runId: string }>();
  const [params] = useSearchParams();
  const a = params.get('a') ?? '';
  const b = params.get('b') ?? '';

  const trialA = useQuery({
    queryKey: ['runs', runId, 'trials', a],
    queryFn: () => runsApi.trial(runId, a),
    enabled: !!runId && !!a,
  });
  const trialB = useQuery({
    queryKey: ['runs', runId, 'trials', b],
    queryFn: () => runsApi.trial(runId, b),
    enabled: !!runId && !!b,
  });

  const task = (trialA.data?.task ?? trialB.data?.task ?? null) as TaskType | null;
  const models = useQuery({
    queryKey: ['describe', 'models', task],
    queryFn: () => describeApi.models(task!),
    enabled: !!task,
    staleTime: 10 * 60 * 1000,
  });
  const [tab, setTab] = useState<'metrics' | 'pipeline' | 'diagnostics'>('metrics');
  const friendly = (id: string | undefined): string => {
    if (!id) return '';
    const m = (models.data ?? []).find((x) => x.id === id);
    return m?.name ?? id;
  };

  const metrics = useMemo(() => {
    const A = trialA.data;
    const B = trialB.data;
    if (!A || !B) return [];
    const keys = new Set<string>();
    for (const k of Object.keys(A.metrics)) keys.add(k);
    for (const k of Object.keys(B.metrics)) keys.add(k);
    const out: { name: string; av: number | null; bv: number | null }[] = [];
    for (const k of keys) {
      const av = typeof A.metrics[k] === 'number' ? (A.metrics[k] as number) : null;
      const bv = typeof B.metrics[k] === 'number' ? (B.metrics[k] as number) : null;
      if (av == null && bv == null) continue;
      out.push({ name: k, av, bv });
    }
    return out;
  }, [trialA.data, trialB.data]);

  if (!a || !b) {
    return (
      <div className="card text-sm text-danger-700 dark:text-danger-400">
        <Trans
          t={t}
          i18nKey="trialCompare.missingParams"
          values={{ query: '?a=<trialId>&b=<trialId>' }}
          components={{ code: <code /> }}
        />
      </div>
    );
  }
  if (trialA.error || trialB.error) {
    return (
      <div className="card text-sm text-danger-700 dark:text-danger-400">
        {errorMessage(trialA.error || trialB.error)}
      </div>
    );
  }

  const A = trialA.data;
  const B = trialB.data;
  const plotKinds = task ? SIDE_BY_SIDE_PLOTS[task] ?? [] : [];
  const compareTabs = [
    ...(metrics.length > 0
      ? [{ value: 'metrics' as const, label: t('trialCompare.metrics'), badge: metrics.length }]
      : []),
    { value: 'pipeline' as const, label: t('trialCompare.pipeline') },
    ...(plotKinds.length > 0
      ? [
          {
            value: 'diagnostics' as const,
            label: t('trialCompare.diagnostics'),
            badge: plotKinds.length,
          },
        ]
      : []),
  ];
  const activeTab = compareTabs.some((c) => c.value === tab) ? tab : compareTabs[0]!.value;

  return (
    <div className="space-y-8">
      <PageHeader
        title={t('trialCompare.title')}
        subtitle={t('trialCompare.subtitle')}
        breadcrumb={
          <>
            <BackButton to={`/runs/${runId}`} />
            <nav className="mb-2">
              <Link to={`/runs/${runId}`} className="hover:text-ink-900 dark:hover:text-ink-50 font-mono">
                {t('runDetail.breadcrumb', { id: runId.slice(0, 8) })}
              </Link>
              <span className="mx-1.5 text-ink-300">/</span>
              <span className="text-ink-700 dark:text-ink-300">{t('trialCompare.crumb')}</span>
            </nav>
          </>
        }
      />

      <section className="grid grid-cols-2 gap-4">
        <TrialCard
          runId={runId}
          trialId={a}
          modelName={friendly(A?.model_id)}
          rank={A?.rank ?? null}
          isBest={A?.is_best ?? false}
        />
        <TrialCard
          runId={runId}
          trialId={b}
          modelName={friendly(B?.model_id)}
          rank={B?.rank ?? null}
          isBest={B?.is_best ?? false}
        />
      </section>

      <Tabs tabs={compareTabs} value={activeTab} onChange={setTab} aria-label={t('trialCompare.sectionsAria')}>
      {activeTab === 'metrics' && (
        <section>
          <h2 className="sr-only">{t('trialCompare.metrics')}</h2>
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2.5 text-left font-medium">{t('trialCompare.metric')}</th>
                  <th className="px-4 py-2.5 text-right font-medium tabular-nums">
                    {t('trialCompare.a')}
                  </th>
                  <th className="px-4 py-2.5 text-right font-medium tabular-nums">
                    {t('trialCompare.b')}
                  </th>
                  <th className="px-4 py-2.5 text-right font-medium tabular-nums">
                    {t('trialCompare.delta')}
                  </th>
                  <th className="px-4 py-2.5 text-center font-medium">{t('trialCompare.winner')}</th>
                </tr>
              </thead>
              <tbody>
                {metrics.map(({ name, av, bv }) => {
                  const lower = ASCENDING_METRICS.has(name);
                  const delta =
                    av != null && bv != null ? bv - av : null;
                  let winner: 'a' | 'b' | 'tie' | null = null;
                  if (av != null && bv != null) {
                    if (av === bv) winner = 'tie';
                    else if (lower) winner = av < bv ? 'a' : 'b';
                    else winner = av > bv ? 'a' : 'b';
                  }
                  return (
                    <tr
                      key={name}
                      className="border-t border-ink-200 dark:border-ink-800"
                    >
                      <td className="px-4 py-2 font-mono text-xs text-ink-700 dark:text-ink-300">
                        {name}
                      </td>
                      <td
                        className={`px-4 py-2 text-right font-mono tabular-nums ${
                          winner === 'a' ? 'text-success-600 font-semibold' : 'text-ink-900 dark:text-ink-50'
                        }`}
                      >
                        {av != null ? formatFixed(av, 4) : EMPTY_VALUE}
                      </td>
                      <td
                        className={`px-4 py-2 text-right font-mono tabular-nums ${
                          winner === 'b' ? 'text-success-600 font-semibold' : 'text-ink-900 dark:text-ink-50'
                        }`}
                      >
                        {bv != null ? formatFixed(bv, 4) : EMPTY_VALUE}
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums text-ink-500 dark:text-ink-400">
                        {delta != null
                          ? `${delta >= 0 ? '+' : ''}${formatFixed(delta, 4)}`
                          : EMPTY_VALUE}
                      </td>
                      <td className="px-4 py-2 text-center text-xs">
                        {winner === 'a' && (
                          <span className="pill-success">{t('trialCompare.a')}</span>
                        )}
                        {winner === 'b' && (
                          <span className="pill-success">{t('trialCompare.b')}</span>
                        )}
                        {winner === 'tie' && (
                          <span className="pill-neutral">{t('trialCompare.tie')}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {activeTab === 'pipeline' && (
      <section>
        <h2 className="sr-only">{t('trialCompare.pipeline')}</h2>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <PipelineDiagram tree={A?.pipeline_tree ?? null} />
          <PipelineDiagram tree={B?.pipeline_tree ?? null} />
        </div>
      </section>
      )}

      {activeTab === 'diagnostics' && (
        <section>
          <h2 className="sr-only">{t('trialCompare.diagnostics')}</h2>
          <div className="space-y-6">
            {plotKinds.map((kind) => (
              <div key={kind} className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <ComparePlot
                  runId={runId}
                  trialId={a}
                  kind={kind}
                  label={t('trialCompare.plotLabel', {
                    side: t('trialCompare.a'),
                    model: friendly(A?.model_id) || A?.model_id || 'a',
                  })}
                />
                <ComparePlot
                  runId={runId}
                  trialId={b}
                  kind={kind}
                  label={t('trialCompare.plotLabel', {
                    side: t('trialCompare.b'),
                    model: friendly(B?.model_id) || B?.model_id || 'b',
                  })}
                />
              </div>
            ))}
          </div>
        </section>
      )}
      </Tabs>
    </div>
  );
}

function TrialCard({
  runId,
  trialId,
  modelName,
  rank,
  isBest,
}: {
  runId: string;
  trialId: string;
  modelName: string;
  rank: number | null;
  isBest: boolean;
}) {
  const { t } = useTranslation('runs');
  return (
    <div className="card">
      <div className="flex items-baseline justify-between gap-2 flex-wrap">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-sm font-semibold text-ink-900 dark:text-ink-50">
              {modelName || trialId.slice(0, 8)}
            </span>
            {rank != null && (
              <span className={`pill-${isBest ? 'success' : 'neutral'}`}>
                {isBest ? t('trialCompare.rankBest', { rank }) : t('trialCompare.rank', { rank })}
              </span>
            )}
          </div>
          <p className="text-xs text-ink-500 dark:text-ink-400 font-mono mt-1">{trialId}</p>
        </div>
        <Link
          to={`/runs/${runId}/trials/${trialId}`}
          className="text-xs text-accent-600 hover:underline"
        >
          {t('trialCompare.open')}
        </Link>
      </div>
    </div>
  );
}

function ComparePlot({
  runId,
  trialId,
  kind,
  label,
}: {
  runId: string;
  trialId: string;
  kind: string;
  label: string;
}) {
  const q = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'plots', kind],
    queryFn: () => runsApi.trialPlot(runId, trialId, kind),
    staleTime: 60_000,
    retry: false,
  });
  const figure = useMemo(() => {
    if (!q.data?.figure) return q.data?.figure;
    const layout = { ...(q.data.figure.layout ?? {}) };
    delete (layout as Record<string, unknown>).title;
    return { ...q.data.figure, layout };
  }, [q.data]);
  return (
    <PlotlyFigure
      figure={figure}
      loading={q.isLoading}
      error={q.error ?? undefined}
      onRetry={() => q.refetch()}
      title={label}
      height={300}
      hideToolbar
    />
  );
}
