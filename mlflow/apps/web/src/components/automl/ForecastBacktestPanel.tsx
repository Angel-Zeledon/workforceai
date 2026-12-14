/**
 * Backtest of a forecasting model: how it would have done at several past
 * dates (error, bias, how often the band held), plus the future forecast with
 * its band. For many series: the largest ones and a bottom-up total check.
 */

import { useMutation } from '@tanstack/react-query';
import { LineChart, Play } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  forecastLabApi,
  type BacktestHierarchy,
  type BacktestResult,
  type BacktestSeries,
} from '@/api/forecastLab';
import { errorMessage } from '@/api/client';
import type { PlotlyFigure as PlotlyFigureData } from '@/api/types';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { Button } from '@/components/ui/Button';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDecimal, formatInteger, formatPercent } from '@/i18n/format';

const WINDOW_CHOICES = [2, 3, 4, 5, 6];
const LEVEL_CHOICES = [0.8, 0.9, 0.95];

const help = (key: string) => `automl.${key}` as HelpId;

type Num = number | null | undefined;

const BAND_COLOR = 'rgba(37, 99, 235, 0.15)';

/** Plotly traces of one series: history, each window's forecast and band, the future. */
// eslint-disable-next-line react-refresh/only-export-components
export function buildFigure(
  data: BacktestSeries,
  labels: { actual: string; backtest: (n: number) => string; future: string; band: string },
): PlotlyFigureData {
  const traces: Array<Record<string, unknown>> = [
    {
      type: 'scatter',
      mode: 'lines',
      name: labels.actual,
      x: data.history.dates,
      y: data.history.values,
      line: { color: '#64748b', width: 1.5 },
    },
  ];
  const band = (x: string[], lower: Num[], upper: Num[], name: string, show: boolean) => {
    traces.push(
      { type: 'scatter', mode: 'lines', x, y: upper, line: { width: 0 }, hoverinfo: 'skip', showlegend: false },
      {
        type: 'scatter',
        mode: 'lines',
        x,
        y: lower,
        line: { width: 0 },
        fill: 'tonexty',
        fillcolor: BAND_COLOR,
        name,
        hoverinfo: 'skip',
        showlegend: show,
      },
    );
  };
  data.windows_detail.forEach((w, i) => {
    band(w.dates, w.lower, w.upper, labels.band, i === 0);
    traces.push({
      type: 'scatter',
      mode: 'lines',
      name: labels.backtest(w.index),
      x: w.dates,
      y: w.forecast,
      line: { color: '#f59e0b', width: 1.5, dash: 'dot' },
    });
  });
  const f = data.future;
  if (f.available && f.dates && f.forecast && f.lower && f.upper) {
    band(f.dates, f.lower, f.upper, labels.band, false);
    traces.push({
      type: 'scatter',
      mode: 'lines',
      name: labels.future,
      x: f.dates,
      y: f.forecast,
      line: { color: '#2563eb', width: 2 },
    });
  }
  return {
    data: traces,
    layout: {
      height: 340,
      margin: { l: 48, r: 12, t: 12, b: 40 },
      legend: { orientation: 'h', y: -0.2 },
      hovermode: 'x unified',
    },
  };
}

function gapText(t: (k: string, o?: Record<string, unknown>) => string, gap: Num): string {
  if (gap == null || Math.abs(gap) < 0.05) return t('forecastLab.hierarchyEqual');
  const text = formatPercent(Math.abs(gap) / 100);
  return t(gap > 0 ? 'forecastLab.hierarchyAbove' : 'forecastLab.hierarchyBelow', { gap: text });
}

function HierarchyNote({ h }: { h: BacktestHierarchy }) {
  const { t } = useTranslation('runs');
  const tt = t as unknown as (k: string, o?: Record<string, unknown>) => string;
  return (
    <div
      data-testid="backtest-hierarchy"
      className="rounded-lg border border-ink-200 p-3 text-[12.5px] text-ink-700 dark:border-ink-700 dark:text-ink-200"
    >
      <h3 className="mb-1 flex items-center gap-1.5 font-semibold text-ink-900 dark:text-ink-50">
        {t('forecastLab.hierarchyTitle')}
        <HelpTip id={help('forecastLabBottomUp')} />
      </h3>
      <p>
        {tt(`forecastLab.note_${h.note_code}`, {
          gap: gapText(tt, h.gap_pct),
          sum: formatDecimal(h.sum_of_series, 1),
          actual: formatDecimal(h.total_actual, 1),
        })}
      </p>
      {h.share_of_total_pct != null && (
        <p className="mt-1 text-ink-500 dark:text-ink-400">
          {t('forecastLab.hierarchyShare', { share: formatPercent(h.share_of_total_pct / 100, 0) })}
        </p>
      )}
      {h.future_sum && (
        <p className="mt-1 text-ink-500 dark:text-ink-400">
          {t('forecastLab.futureSumTitle', {
            values: h.future_sum.forecast
              .slice(0, 6)
              .map((v) => formatDecimal(v, 1))
              .join(', '),
          })}
        </p>
      )}
    </div>
  );
}

export function ForecastBacktestPanel({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('runs');
  const [windows, setWindows] = useState(3);
  const [level, setLevel] = useState(0.9);
  const [picked, setPicked] = useState<string | null>(null);
  const run = useMutation<BacktestResult, Error>({
    mutationFn: () => forecastLabApi.backtest(runId, trialId, { windows, coverage: level }),
    onSuccess: () => setPicked(null),
  });
  const result = run.data;

  const shown: BacktestSeries | null = useMemo(() => {
    if (!result) return null;
    if (result.mode === 'single') return result;
    return result.series.find((s) => s.series === picked) ?? result.series[0] ?? null;
  }, [result, picked]);

  const figure = useMemo(
    () =>
      shown
        ? buildFigure(shown, {
            actual: t('forecastLab.traceActual'),
            backtest: (n) => t('forecastLab.traceBacktest', { n }),
            future: t('forecastLab.traceFuture'),
            band: t('forecastLab.traceBand'),
          })
        : null,
    [shown, t],
  );
  const levelText = formatPercent(result?.coverage_target ?? level, 0);

  return (
    <section data-testid="forecast-backtest" className="space-y-3">
      <div>
        <h2 className="h-section mb-1 flex items-center gap-2">
          <LineChart className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          {t('forecastLab.title')}
          <HelpTip id={help('forecastLab')} />
        </h2>
        <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('forecastLab.intro')}</p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <div>
          <div className="flex items-center gap-1">
            <label
              htmlFor="backtest-windows"
              className="mb-1 flex items-center gap-1 text-[12px] font-medium text-ink-700 dark:text-ink-200"
            >
              {t('forecastLab.windows')}
            </label>
            <HelpTip id={help('forecastLabWindows')} />
          </div>
          <Select
            id="backtest-windows"
            className="w-24"
            value={String(windows)}
            onChange={(v) => setWindows(Number(v))}
            options={WINDOW_CHOICES.map((n) => ({
              value: String(n),
              label: t('forecastLab.windowsOption', { count: n }),
            }))}
          />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label
              htmlFor="backtest-level"
              className="mb-1 flex items-center gap-1 text-[12px] font-medium text-ink-700 dark:text-ink-200"
            >
              {t('forecastLab.level')}
            </label>
            <HelpTip id={help('forecastLabLevel')} />
          </div>
          <Select
            id="backtest-level"
            className="w-24"
            value={String(level)}
            onChange={(v) => setLevel(Number(v))}
            options={LEVEL_CHOICES.map((c) => ({
              value: String(c),
              label: t('forecastLab.levelOption', { percent: formatPercent(c, 0) }),
            }))}
          />
        </div>
        <Button variant="primary" icon={Play} onClick={() => run.mutate()} disabled={run.isPending}>
          {run.isPending
            ? t('forecastLab.running')
            : result
              ? t('forecastLab.rerun')
              : t('forecastLab.run')}
        </Button>
      </div>

      {run.isError && (
        <p role="alert" className="text-[12.5px] text-red-700 dark:text-red-300">
          {t('forecastLab.failed')} {errorMessage(run.error)}
        </p>
      )}

      {result && shown && (
        <div className="space-y-3" data-testid="backtest-result">
          <p className="text-[13px] text-ink-800 dark:text-ink-100">
            {t(result.summary.mape != null ? 'forecastLab.summary' : 'forecastLab.summaryNoMape', {
              windows: formatInteger(result.windows),
              horizon: formatInteger(result.fh),
              mae: formatDecimal(result.summary.mae, 2),
              mape: result.summary.mape != null ? formatPercent(result.summary.mape / 100, 1) : '',
              coverage: formatPercent(result.summary.coverage, 0),
              goal: levelText,
            })}
          </p>
          <p className="text-[12px] text-ink-500 dark:text-ink-400">
            {result.interval_method === 'model'
              ? t('forecastLab.methodModel')
              : t('forecastLab.methodEmpirical', { level: levelText })}
          </p>

          {result.mode === 'panel' && (
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <label htmlFor="backtest-series" className="text-[12px] font-medium text-ink-700 dark:text-ink-200">
                  {t('forecastLab.series')}
                </label>
                <Select
                  id="backtest-series"
                  className="w-48"
                  value={result.series.find((s) => s === shown)?.series ?? ''}
                  onChange={setPicked}
                  options={result.series.map((s) => ({ value: s.series, label: s.series }))}
                />
              </div>
              {result.skipped.length > 0 && (
                <p className="text-[12px] text-amber-700 dark:text-amber-300">
                  {t('forecastLab.skipped', { count: result.skipped.length })}
                </p>
              )}
            </div>
          )}

          {figure && (
            <PlotlyFigure
              figure={figure}
              ariaLabel={t('forecastLab.chartAria')}
              title={t('forecastLab.chartTitle')}
            />
          )}
          {!shown.future.available && (
            <p className="text-[12.5px] text-ink-600 dark:text-ink-300" data-testid="backtest-no-future">
              {shown.future.reason_code === 'future_needs_covariates'
                ? t('forecastLab.futureNeedsCovariates')
                : t('forecastLab.futureFailed')}
            </p>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[480px] text-left text-[12.5px]" aria-label={t('forecastLab.tableTitle')}>
              <thead className="text-ink-500 dark:text-ink-400">
                <tr>
                  <th scope="col" className="py-1 pr-3 font-medium">{t('forecastLab.colWindow')}</th>
                  <th scope="col" className="py-1 pr-3 font-medium">{t('forecastLab.colPeriod')}</th>
                  <th scope="col" className="py-1 pr-3 text-right font-medium">{t('forecastLab.colMae')}</th>
                  <th scope="col" className="py-1 pr-3 text-right font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('forecastLab.colMape')}
                      <HelpTip id={help('forecastLabMape')} />
                    </span>
                  </th>
                  <th scope="col" className="py-1 pr-3 text-right font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('forecastLab.colBias')}
                      <HelpTip id={help('forecastLabBias')} />
                    </span>
                  </th>
                  <th scope="col" className="py-1 text-right font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('forecastLab.colCoverage')}
                      <HelpTip id={help('forecastLabCoverage')} />
                    </span>
                  </th>
                </tr>
              </thead>
              <tbody className="text-ink-800 dark:text-ink-100">
                {shown.windows_detail.map((w) => (
                  <tr key={w.index} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="py-1 pr-3">{w.index}</td>
                    <td className="py-1 pr-3">{t('forecastLab.periodRange', { start: w.start, end: w.end })}</td>
                    <td className="py-1 pr-3 text-right tabular-nums">{formatDecimal(w.mae, 2)}</td>
                    <td className="py-1 pr-3 text-right tabular-nums">
                      {w.mape != null ? formatPercent(w.mape / 100, 1) : '-'}
                    </td>
                    <td className="py-1 pr-3 text-right tabular-nums">{formatDecimal(w.bias, 2)}</td>
                    <td className="py-1 text-right tabular-nums">{formatPercent(w.coverage, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {result.mode === 'panel' && <HierarchyNote h={result.hierarchy} />}
        </div>
      )}
    </section>
  );
}
