/**
 * The run's Compare tab (`/runs/:runId?tab=compare&a=<trialId>&b=<trialId>`).
 *
 * Side-by-side view of two trials from the same run:
 *   [pickers: model A / model B, defaulting to the two best]
 *   [headers: per-trial rank + Open link]
 *   [Metrics diff table — each metric row, who wins highlighted]
 *   [Pipeline diagrams stacked side-by-side]
 *   [Plots overlay — confusion matrix + ROC for both trials]
 *
 * Read-only — promote/notes happen on the per-trial detail page. This is a
 * "spot the difference" surface, nothing more.
 */

import { useMemo, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useRunLinks } from '@/nav/runLinks';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { PipelineDiagram } from '@/components/PipelineDiagram';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import type { TaskType } from '@/api/types';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { EMPTY_VALUE, formatFixed } from '@/i18n/format';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import type { RunResultsData } from './useRunResults';
import { MetricHelp } from '@/components/MetricHelp';

const ASCENDING_METRICS = new Set(['MAE', 'MSE', 'RMSE', 'RMSLE', 'MAPE', 'TT (Sec)']);

const SIDE_BY_SIDE_PLOTS: Record<string, string[]> = {
  classification: ['confusion_matrix', 'roc_curve', 'pr_curve'],
  regression: ['prediction_error', 'residuals'],
  clustering: ['silhouette_plot'],
  anomaly: ['score_distribution'],
};

type View = 'metrics' | 'pipeline' | 'diagnostics';

export function TrialComparePanel({ data }: { data: RunResultsData }) {
  const { t } = useTranslation('runs');
  const { runId, ranked, nameOf, trials: trialList } = data;
  const [params, setParams] = useSearchParams();

  // Trials that can be compared: the ones that trained, in leaderboard order.
  const candidates = useMemo(() => ranked.filter((x) => x.status === 'succeeded'), [ranked]);
  const a = params.get('a') ?? candidates[0]?.id ?? '';
  const b = params.get('b') ?? candidates.find((c) => c.id !== a)?.id ?? '';
  const pick = (side: 'a' | 'b', id: string) =>
    setParams(
      (prev) => {
        const nextParams = new URLSearchParams(prev);
        nextParams.set('a', side === 'a' ? id : a);
        nextParams.set('b', side === 'b' ? id : b);
        return nextParams;
      },
      { replace: true },
    );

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
  // In the URL like the pair: leaving and coming back shows the same comparison.
  const view = params.get('view');
  const setView = (v: View) =>
    setParams(
      (prev) => {
        const nextParams = new URLSearchParams(prev);
        nextParams.set('view', v);
        return nextParams;
      },
      { replace: true },
    );
  const labelOf = (id: string, modelId: string | undefined): string => {
    const row = ranked.find((x) => x.id === id);
    return row ? nameOf(row) : (modelId ?? '');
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

  if (trialList.isLoading) {
    return <p className="py-6 text-sm text-ink-500 dark:text-ink-400">{t('runResults.loading')}</p>;
  }
  if (!a || !b) {
    return (
      <div className="rounded-xl border border-dashed border-ink-300 px-6 py-8 text-center text-sm text-ink-500 dark:border-ink-700 dark:text-ink-400">
        {t('runPage.compare.needTwo')}
      </div>
    );
  }

  // Keep a deep-linked trial selectable even when it is not a candidate.
  const options = [
    ...candidates.map((c) => ({ value: c.id, label: nameOf(c) })),
    ...[a, b]
      .filter((id, i, all) => all.indexOf(id) === i && !candidates.some((c) => c.id === id))
      .map((id) => ({ value: id, label: labelOf(id, undefined) || id.slice(0, 8) })),
  ];

  const A = trialA.data;
  const B = trialB.data;
  const plotKinds = task ? (SIDE_BY_SIDE_PLOTS[task] ?? []) : [];
  const views = [
    ...(metrics.length > 0 ? [{ value: 'metrics' as const, label: t('trialCompare.metrics') }] : []),
    { value: 'pipeline' as const, label: t('trialCompare.pipeline') },
    ...(plotKinds.length > 0
      ? [{ value: 'diagnostics' as const, label: t('trialCompare.diagnostics') }]
      : []),
  ];
  const activeView: View = views.find((c) => c.value === view)?.value ?? views[0]!.value;
  const loadError = trialA.error || trialB.error;

  return (
    <div className="space-y-5">
      <p className="text-[13px] text-ink-500 dark:text-ink-400">
        {t('trialCompare.subtitle')} <HelpTip id="runs.compare" />
      </p>
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {(['a', 'b'] as const).map((side) => {
          const id = side === 'a' ? a : b;
          const detail = side === 'a' ? A : B;
          return (
            <TrialCard
              key={side}
              side={side}
              runId={runId}
              trialId={id}
              rank={detail?.rank ?? null}
              isBest={detail?.is_best ?? false}
              picker={
                <div className="flex items-center gap-1.5">
                  <Select
                    aria-label={t(side === 'a' ? 'runPage.compare.pickA' : 'runPage.compare.pickB')}
                    options={options}
                    value={id}
                    onChange={(v) => pick(side, v)}
                    className="min-w-0 flex-1"
                  />
                  <HelpTip id="runs.tcPickTrial" />
                </div>
              }
            />
          );
        })}
      </section>

      {a && a === b ? (
        <div className="card text-sm text-amber-700 dark:text-amber-400" role="status">
          {t('trialCompare.sameModel')}
        </div>
      ) : loadError ? (
        <div className="card text-sm text-danger-700 dark:text-danger-400">{errorMessage(loadError)}</div>
      ) : (
        <div className="space-y-4">
          <SegmentedControl
            aria-label={t('trialCompare.sectionsAria')}
            className="w-fit max-w-full overflow-x-auto"
            buttonClassName="shrink-0 whitespace-nowrap"
            options={views}
            value={activeView}
            onChange={setView}
          />

          {activeView === 'metrics' && (
            <section>
              <h2 className="sr-only">{t('trialCompare.metrics')}</h2>
              <div className="card overflow-x-auto p-0">
                <table className="w-full text-sm">
                  <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                    <tr>
                      <th className="px-4 py-2.5 text-left font-medium">{t('trialCompare.metric')}</th>
                      <th className="px-4 py-2.5 text-right font-medium tabular-nums">{t('trialCompare.a')}</th>
                      <th className="px-4 py-2.5 text-right font-medium tabular-nums">{t('trialCompare.b')}</th>
                      <th className="px-4 py-2.5 text-right font-medium tabular-nums whitespace-nowrap">
                        <WithHelp id="runs.delta">{t('trialCompare.delta')}</WithHelp>
                      </th>
                      <th className="px-4 py-2.5 text-center font-medium">
                        <WithHelp id="runs.winner">{t('trialCompare.winner')}</WithHelp>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.map(({ name, av, bv }) => {
                      const lower = ASCENDING_METRICS.has(name);
                      const delta = av != null && bv != null ? bv - av : null;
                      let winner: 'a' | 'b' | 'tie' | null = null;
                      if (av != null && bv != null) {
                        if (av === bv) winner = 'tie';
                        else if (lower) winner = av < bv ? 'a' : 'b';
                        else winner = av > bv ? 'a' : 'b';
                      }
                      return (
                        <tr key={name} className="border-t border-ink-200 dark:border-ink-800">
                          <td className="px-4 py-2 font-mono text-xs text-ink-700 dark:text-ink-300">
                            <span className="inline-flex items-center gap-1">
                              {name}
                              <MetricHelp metric={name} />
                            </span>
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
                            {delta != null ? `${delta >= 0 ? '+' : ''}${formatFixed(delta, 4)}` : EMPTY_VALUE}
                          </td>
                          <td className="px-4 py-2 text-center text-xs">
                            {winner === 'a' && <span className="pill-success">{t('trialCompare.a')}</span>}
                            {winner === 'b' && <span className="pill-success">{t('trialCompare.b')}</span>}
                            {winner === 'tie' && <span className="pill-neutral">{t('trialCompare.tie')}</span>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {activeView === 'pipeline' && (
            <section>
              <h2 className="sr-only">{t('trialCompare.pipeline')}</h2>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <PipelineDiagram tree={A?.pipeline_tree ?? null} />
                <PipelineDiagram tree={B?.pipeline_tree ?? null} />
              </div>
            </section>
          )}

          {activeView === 'diagnostics' && (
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
                        model: labelOf(a, A?.model_id) || 'a',
                      })}
                    />
                    <ComparePlot
                      runId={runId}
                      trialId={b}
                      kind={kind}
                      label={t('trialCompare.plotLabel', {
                        side: t('trialCompare.b'),
                        model: labelOf(b, B?.model_id) || 'b',
                      })}
                    />
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}

function TrialCard({
  side,
  runId,
  trialId,
  rank,
  isBest,
  picker,
}: {
  side: 'a' | 'b';
  runId: string;
  trialId: string;
  rank: number | null;
  isBest: boolean;
  picker: ReactNode;
}) {
  const links = useRunLinks();
  const { t } = useTranslation('runs');
  return (
    <div className="card space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-ink-100 text-[12px] font-semibold text-ink-700 dark:bg-ink-800 dark:text-ink-200">
          {t(side === 'a' ? 'trialCompare.a' : 'trialCompare.b')}
        </span>
        <div className="flex items-center gap-2">
          {rank != null && (
            <span className={`pill-${isBest ? 'success' : 'neutral'}`}>
              {isBest ? t('trialCompare.rankBest', { rank }) : t('trialCompare.rank', { rank })}
            </span>
          )}
          <Link to={links.model(runId, trialId)} className="text-xs text-accent-600 hover:underline">
            {t('trialCompare.open')}
          </Link>
        </div>
      </div>
      {picker}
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
