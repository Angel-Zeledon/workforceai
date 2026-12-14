/**
 * Building blocks of the compare page and of report blocks: each takes the
 * compare payload of some runs and draws one view of it.
 */
import { useId, useMemo, useState } from 'react';
import { useQueries } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { trackingReportsApi, type CompareData, type ConfusionPreview } from '@/api/trackingReports';
import { ConfusionMatrixGrid } from '@/components/tracking/ConfusionMatrixGrid';
import { StepLineChart } from '@/components/tracking/StepLineChart';
import { seriesColor } from '@/components/tracking/chartMath';
import { Select } from '@/components/ui/Select';
import { EMPTY_VALUE, formatDecimal } from '@/i18n/format';
import { ParallelCoordinates } from './ParallelCoordinates';
import { ScatterPlot } from './ScatterPlot';
import {
  axisValues,
  bestIndexes,
  buildAxes,
  isSystemKey,
  parseAxisId,
  runLabel,
  seriesFor,
  type Axis,
} from './compareData';

const TH = 'px-3 py-2 font-medium';

export function RunLegend({ d, linkRuns = true }: { d: CompareData; linkRuns?: boolean }) {
  return (
    <span className="inline-flex flex-wrap gap-x-4 gap-y-1">
      {d.runs.map((r, i) => {
        const dot = (
          <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: seriesColor(i) }} />
        );
        return linkRuns ? (
          <Link key={r.id} to={`/runs/${r.id}`} className="inline-flex items-center gap-1.5 hover:underline">
            {dot}
            {runLabel(d, i)}
          </Link>
        ) : (
          <span key={r.id} className="inline-flex items-center gap-1.5">
            {dot}
            {runLabel(d, i)}
          </span>
        );
      })}
    </span>
  );
}

/** Params of the runs side by side; the ones that differ come first. */
export function ParamsDiffTable({ d, onlyDiff }: { d: CompareData; onlyDiff: boolean }) {
  const { t } = useTranslation('reports');
  const rows = useMemo(() => {
    const all = onlyDiff ? d.params.filter((p) => p.differs) : d.params;
    return [...all].sort((a, b) => Number(b.differs) - Number(a.differs));
  }, [d.params, onlyDiff]);
  if (rows.length === 0)
    return <p className="text-sm text-ink-500">{d.params.length === 0 ? t('compare.noParams') : t('compare.sameParams')}</p>;
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-sm">
        <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
          <tr>
            <th className={`${TH} text-left`}>{t('compare.param')}</th>
            {d.runs.map((_, i) => (
              <th key={i} className={`${TH} text-left`}>
                {runLabel(d, i)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.key} data-differs={p.differs || undefined} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
              <td className="px-3 py-2 font-mono text-xs">{p.key}</td>
              {p.values.map((v, i) => (
                <td key={i} className={`break-all px-3 py-2 font-mono text-xs ${p.differs ? 'bg-accent-50/60 dark:bg-accent-500/10' : ''}`}>
                  {v ?? EMPTY_VALUE}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Final value of each metric per run; the best run of each row is marked. */
export function FinalMetricsTable({ d, keys }: { d: CompareData; keys?: readonly string[] }) {
  const { t } = useTranslation('reports');
  const rows = d.metrics.filter((m) => (keys ? keys.includes(m.key) : !isSystemKey(m.key)));
  if (rows.length === 0) return <p className="text-sm text-ink-500">{t('compare.noMetrics')}</p>;
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-sm">
        <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
          <tr>
            <th className={`${TH} text-left`}>{t('compare.metric')}</th>
            {d.runs.map((_, i) => (
              <th key={i} className={`${TH} text-right`}>
                {runLabel(d, i)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => {
            const best = bestIndexes(m.key, m.values);
            return (
              <tr key={m.key} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                <td className="px-3 py-2 font-mono text-xs">{m.key}</td>
                {m.values.map((v, i) => (
                  <td
                    key={i}
                    data-best={best.has(i) || undefined}
                    className={`px-3 py-2 text-right tabular-nums ${
                      best.has(i) ? 'bg-success-50 font-semibold text-success-800 dark:bg-success-500/15 dark:text-success-300' : ''
                    }`}
                  >
                    {v == null ? EMPTY_VALUE : formatDecimal(v, 4)}
                    {best.has(i) && <span className="sr-only"> {t('compare.best')}</span>}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Chosen params / metrics (any axis ids) as columns, one row per run. */
export function ValuesTable({ d, columns }: { d: CompareData; columns: readonly string[] }) {
  const { t } = useTranslation('reports');
  const axes = columns.map(parseAxisId).filter((a): a is Axis => a !== null);
  if (axes.length === 0) return <p className="text-sm text-ink-500">{t('table.noColumns')}</p>;
  const cols = axes.map((a) => axisValues(d, a));
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-sm">
        <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
          <tr>
            <th className={`${TH} text-left`}>{t('chart.run')}</th>
            {axes.map((a) => (
              <th key={a.id} className={`${TH} text-left font-mono text-xs`}>
                {a.key}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {d.runs.map((_, ri) => (
            <tr key={ri} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
              <td className="px-3 py-2">{runLabel(d, ri)}</td>
              {cols.map((c, ci) => {
                const v = c[ri] ?? null;
                return (
                  <td key={ci} className="px-3 py-2 text-xs tabular-nums">
                    {v === null ? EMPTY_VALUE : typeof v === 'number' ? formatDecimal(v, 4) : v}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One overlaid line chart per metric key. */
export function MetricCharts({
  d,
  keys,
  x = 'step',
  smoothing = 0,
  logY = false,
}: {
  d: CompareData;
  keys: readonly string[];
  x?: 'step' | 'time';
  smoothing?: number;
  logY?: boolean;
}) {
  const { t } = useTranslation('reports');
  if (keys.length === 0) return <p className="text-sm text-ink-500">{t('compare.noMetrics')}</p>;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {keys.map((key) => (
        <div key={key} className="card">
          <StepLineChart
            title={key}
            series={seriesFor(d, key, x)}
            smoothing={smoothing}
            logY={logY}
            xMode={x === 'time' ? 'relative' : 'step'}
          />
        </div>
      ))}
    </div>
  );
}

export function AxisSelect({
  axes,
  value,
  onChange,
  label,
}: {
  axes: readonly Axis[];
  value: string;
  onChange: (id: string) => void;
  label: string;
}) {
  const id = useId();
  return (
    <div className="min-w-[10rem]">
      <label htmlFor={id} className="mb-1 block text-xs text-ink-500 dark:text-ink-400">
        {label}
      </label>
      <Select
        id={id}
        value={value}
        onChange={onChange}
        options={axes.map((a) => ({ value: a.id, label: a.key }))}
      />
    </div>
  );
}

/** Pick which params / metrics become axes or columns. */
export function AxisChecklist({
  axes,
  selected,
  onChange,
  legend,
}: {
  axes: readonly Axis[];
  selected: readonly string[];
  onChange: (ids: string[]) => void;
  legend: string;
}) {
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1 text-xs text-ink-500 dark:text-ink-400">{legend}</legend>
      <div className="flex max-h-32 flex-wrap gap-x-4 gap-y-1 overflow-y-auto text-sm">
        {axes.map((a) => (
          <label key={a.id} className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={selected.includes(a.id)}
              onChange={(e) =>
                onChange(
                  e.target.checked
                    ? axes.filter((x) => x.id === a.id || selected.includes(x.id)).map((x) => x.id)
                    : selected.filter((s) => s !== a.id),
                )
              }
            />
            <span className="font-mono text-xs">{a.key}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function ScatterView({ d, x, y }: { d: CompareData; x: string; y: string }) {
  const { t } = useTranslation('reports');
  const ax = parseAxisId(x);
  const ay = parseAxisId(y);
  if (!ax || !ay) return <p className="text-sm text-ink-500">{t('scatter.pick')}</p>;
  const xv = axisValues(d, ax);
  const yv = axisValues(d, ay);
  return (
    <ScatterPlot
      title={`${ay.key} / ${ax.key}`}
      xLabel={ax.key}
      yLabel={ay.key}
      points={d.runs.map((r, i) => ({ id: r.id, label: runLabel(d, i), color: seriesColor(i), x: xv[i] ?? null, y: yv[i] ?? null }))}
    />
  );
}

export function ParallelView({ d, columns }: { d: CompareData; columns: readonly string[] }) {
  const { t } = useTranslation('reports');
  const axes = columns.map(parseAxisId).filter((a): a is Axis => a !== null);
  return (
    <ParallelCoordinates
      title={t('parallel.title')}
      runs={d.runs.map((r, i) => ({ id: r.id, label: runLabel(d, i), color: seriesColor(i) }))}
      axes={axes.map((a) => ({ id: a.id, label: a.key, values: axisValues(d, a) }))}
    />
  );
}

/** Confusion matrices of one name, side by side for every run that logged it. */
export function ConfusionCompare({ d }: { d: CompareData }) {
  const { t } = useTranslation('reports');
  const names = useMemo(() => [...new Set(d.runs.flatMap((r) => r.confusion_matrices ?? []))], [d.runs]);
  const [picked, setPicked] = useState<string>('');
  const name = names.includes(picked) ? picked : (names[0] ?? '');
  const withMatrix = d.runs.map((r, i) => ({ r, i })).filter(({ r }) => (r.confusion_matrices ?? []).includes(name));
  const previews = useQueries({
    queries: withMatrix.map(({ r }) => ({
      queryKey: ['tracking-preview', r.id, name],
      queryFn: () => trackingReportsApi.previewFile(r.id, `confusion_matrices/${name}`),
      enabled: !!name,
    })),
  });
  const nameId = useId();
  if (names.length === 0) return <p className="text-sm text-ink-500">{t('confusion.none')}</p>;
  return (
    <div className="space-y-3">
      <div className="max-w-xs">
        <label htmlFor={nameId} className="mb-1 block text-xs text-ink-500 dark:text-ink-400">
          {t('confusion.pick')}
        </label>
        <Select id={nameId} value={name} onChange={setPicked} options={names.map((n) => ({ value: n, label: n }))} />
      </div>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {withMatrix.map(({ r, i }, k) => {
          const q = previews[k];
          const data = q?.data as ConfusionPreview | { kind: string } | undefined;
          return (
            <div key={r.id} className="card min-w-0 space-y-2">
              <p className="inline-flex items-center gap-1.5 text-sm font-medium">
                <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: seriesColor(i) }} />
                {runLabel(d, i)}
              </p>
              {q?.isLoading ? (
                <p className="text-sm text-ink-500">{t('states.loading')}</p>
              ) : q?.isError || !data || data.kind !== 'confusion_matrix' ? (
                <p role="alert" className="text-sm text-danger-600">
                  {t('confusion.failed')}
                </p>
              ) : (
                <ConfusionMatrixGrid labels={(data as ConfusionPreview).labels} matrix={(data as ConfusionPreview).matrix} />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export { buildAxes };
