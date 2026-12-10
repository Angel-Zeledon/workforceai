/** Charts of an optimization study: progress, learning curves, Pareto front and parallel coordinates. */
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { HpoAnalysis, HpoObjective, HpoTrial } from '@/api/types';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { PLOT_COLORS } from '@/hooks/usePlotlyTheme';
import { formatNumber } from '@/i18n/format';
import {
  axisEnd,
  curvesFigure,
  historyFigure,
  paretoFigure,
  parallelModel,
  type HpoPlotLabels,
} from '@/pages/hpoPlots';

function useLabels(): HpoPlotLabels {
  const { t } = useTranslation('hpo');
  return useMemo(
    () => ({
      trial: t('plots.trial'),
      best: t('plots.best'),
      infeasible: t('plots.infeasible'),
      step: t('plots.step'),
      front: t('plots.front'),
      others: t('plots.others'),
    }),
    [t],
  );
}

/** Result of every trial and the best so far. */
export function HistoryPlot({ history, metric }: { history: HpoAnalysis['history']; metric?: string }) {
  const { t } = useTranslation('hpo');
  const labels = useLabels();
  const fig = useMemo(() => historyFigure(history, labels, metric), [history, labels, metric]);
  if (!history.some((h) => h.value !== null)) return <p className="text-sm text-ink-500">{t('plots.empty')}</p>;
  const best = history.filter((h) => h.best_so_far !== null).at(-1)?.best_so_far;
  return (
    <PlotlyFigure
      figure={fig}
      ariaLabel={t('detail.history')}
      summary={t('plots.historySummary', {
        count: history.filter((h) => h.value !== null).length,
        best: best === null || best === undefined ? '-' : formatNumber(best, { maximumFractionDigits: 4 }),
      })}
      showDataTable={false}
      hideToolbar
    />
  );
}

/** Value reported at each step of a trial (fold or iteration). */
export function CurvesPlot({ curves, metric }: { curves: HpoAnalysis['curves']; metric?: string }) {
  const { t } = useTranslation('hpo');
  const labels = useLabels();
  const fig = useMemo(() => curvesFigure(curves, labels, metric), [curves, labels, metric]);
  if (!fig) return <p className="text-sm text-ink-500">{t('plots.curvesEmpty')}</p>;
  return (
    <PlotlyFigure
      figure={fig}
      ariaLabel={t('detail.curves')}
      summary={t('plots.curvesSummary', { count: fig.data.length })}
      showDataTable={false}
      hideToolbar
    />
  );
}

/** Two or three goals: the trade-off front against the other trials. */
export function ParetoPlot({
  trials,
  front,
  objectives,
}: {
  trials: HpoTrial[];
  front: HpoTrial[];
  objectives: HpoObjective[];
}) {
  const { t } = useTranslation('hpo');
  const labels = useLabels();
  const fig = useMemo(() => paretoFigure(trials, front, objectives, labels), [trials, front, objectives, labels]);
  if (!fig) return <p className="text-sm text-ink-500">{t('plots.empty')}</p>;
  return (
    <PlotlyFigure
      figure={fig}
      ariaLabel={t('detail.pareto')}
      summary={t('plots.paretoSummary', { count: front.length })}
      showDataTable={false}
      hideToolbar
    />
  );
}

const AXIS_GAP = 96;
const PAD_X = 28;
const TOP = 26;
const HEIGHT = 230;

/** One line per trial across an axis per setting plus the result; the best trials stand out. */
export function ParallelPlot({
  parallel,
  maximize,
  metric,
  logParams,
}: {
  parallel: HpoAnalysis['parallel'];
  maximize: boolean;
  metric: string;
  logParams?: string[];
}) {
  const { t } = useTranslation('hpo');
  const model = useMemo(() => parallelModel(parallel, { maximize, logParams }), [parallel, maximize, logParams]);
  if (model.lines.length === 0 || parallel.params.length === 0)
    return <p className="text-sm text-ink-500">{t('plots.empty')}</p>;
  const width = PAD_X * 2 + AXIS_GAP * (model.axes.length - 1);
  const x = (i: number) => PAD_X + i * AXIS_GAP;
  const y = (v: number) => TOP + (1 - v) * (HEIGHT - TOP - 14);
  const colour = (score: number | null) => {
    if (score === null) return 'rgb(161, 161, 170)';
    const mix = (a: number, b: number) => Math.round(a + (b - a) * score);
    // muted zinc (poor) to the chart's orange (good)
    return `rgb(${mix(161, 249)}, ${mix(161, 115)}, ${mix(170, 22)})`;
  };
  const ordered = [...model.lines].sort((a, b) => (a.score ?? -1) - (b.score ?? -1));
  const best = model.lines.filter((l) => l.best).map((l) => l.number);
  return (
    <div className="overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${HEIGHT}`}
        width={width}
        height={HEIGHT}
        role="img"
        aria-label={t('plots.parallelSummary', { count: model.lines.length, metric, best: best.join(', ') || '-' })}
        className="max-w-none"
        data-testid="parallel-plot"
      >
        {model.axes.map((a, i) => (
          <g key={a.name}>
            <line x1={x(i)} x2={x(i)} y1={y(1)} y2={y(0)} className="stroke-ink-300 dark:stroke-ink-600" />
            <text x={x(i)} y={12} textAnchor="middle" className="fill-ink-700 text-[10px] font-medium dark:fill-ink-200">
              {a.name === '__result__' ? metric : a.name}
            </text>
            <text x={x(i)} y={y(1) - 4} textAnchor="middle" className="fill-ink-500 text-[9px] dark:fill-ink-400">
              {axisEnd(a, true)}
            </text>
            <text x={x(i)} y={y(0) + 11} textAnchor="middle" className="fill-ink-500 text-[9px] dark:fill-ink-400">
              {axisEnd(a, false)}
            </text>
          </g>
        ))}
        {ordered.map((l) => {
          const pts = l.at.flatMap((v, i) => (v === null ? [] : [`${x(i).toFixed(1)},${y(v).toFixed(1)}`]));
          if (pts.length < 2) return null;
          return (
            <polyline
              key={l.number}
              data-trial={l.number}
              points={pts.join(' ')}
              fill="none"
              stroke={l.best ? PLOT_COLORS.highlight : colour(l.score)}
              strokeWidth={l.best ? 2.5 : 1.2}
              strokeOpacity={l.state === 'pruned' ? 0.35 : l.best ? 1 : 0.7}
              strokeDasharray={l.state === 'pruned' ? '3 3' : undefined}
            />
          );
        })}
      </svg>
    </div>
  );
}
