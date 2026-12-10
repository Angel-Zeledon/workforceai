/**
 * Pure data transforms behind the optimization charts: the API's `analysis` and trial rows
 * go in, Plotly figures (history, learning curves, Pareto front) or a plain model (parallel
 * coordinates, drawn as SVG because the basic Plotly bundle has no `parcoords`) come out.
 * Kept free of React so they are cheap to test.
 */
import type { HpoAnalysis, HpoObjective, HpoParallelRow, HpoTrial, PlotlyFigure } from '@/api/types';
import { PLOT_COLORS } from '@/hooks/usePlotlyTheme';

export interface HpoPlotLabels {
  trial: string;
  best: string;
  infeasible: string;
  step: string;
  front: string;
  others: string;
}

const MUTED = 'rgb(161, 161, 170)';

/** Trial number against result: every finished trial as a dot, the best so far as a step line. */
export function historyFigure(history: HpoAnalysis['history'], labels: HpoPlotLabels, metric?: string): PlotlyFigure {
  const dots = history.filter((h) => h.value !== null);
  const bestLine = history.filter((h) => h.best_so_far !== null);
  return {
    data: [
      {
        type: 'scatter',
        mode: 'markers',
        name: labels.trial,
        x: dots.map((h) => h.number),
        y: dots.map((h) => h.value),
        marker: { color: dots.map((h) => (h.feasible === false ? PLOT_COLORS.base : PLOT_COLORS.primary)), size: 7 },
        text: dots.map((h) => (h.feasible === false ? labels.infeasible : '')),
      },
      {
        type: 'scatter',
        mode: 'lines',
        name: labels.best,
        x: bestLine.map((h) => h.number),
        y: bestLine.map((h) => h.best_so_far),
        line: { color: PLOT_COLORS.reference, width: 2, shape: 'hv' },
      },
    ],
    layout: {
      height: 300,
      margin: { l: 56, r: 16, t: 16, b: 44 },
      xaxis: { title: { text: labels.trial }, dtick: dots.length > 0 && history.length <= 20 ? 1 : undefined },
      yaxis: { title: { text: metric ?? '' } },
      legend: { orientation: 'h', y: -0.25 },
    },
  };
}

/** Learning curves: the value reported at each step, one line per trial; stopped-early ones are dashed. */
export function curvesFigure(curves: HpoAnalysis['curves'], labels: HpoPlotLabels, metric?: string): PlotlyFigure | null {
  const traces = curves
    .map((c) => {
      const pts = Object.entries(c.steps)
        .map(([k, v]) => [Number(k), v] as [number, number])
        .filter(([k, v]) => Number.isFinite(k) && Number.isFinite(v))
        .sort((a, b) => a[0] - b[0]);
      return { c, pts };
    })
    .filter(({ pts }) => pts.length > 0);
  if (traces.length === 0) return null;
  return {
    data: traces.map(({ c, pts }) => ({
      type: 'scatter',
      mode: pts.length === 1 ? 'markers' : 'lines+markers',
      name: `#${c.number}`,
      x: pts.map((p) => p[0]),
      y: pts.map((p) => p[1]),
      line: { width: 1.5, dash: c.state === 'pruned' ? 'dot' : 'solid' },
      marker: { size: 4 },
      showlegend: traces.length <= 12,
    })),
    layout: {
      height: 300,
      margin: { l: 56, r: 16, t: 16, b: 44 },
      xaxis: { title: { text: labels.step } },
      yaxis: { title: { text: metric ?? '' } },
      legend: { orientation: 'h', y: -0.25 },
    },
  };
}

/** Which trials sit on the front: the ones in `front`, matched by number. */
export function paretoSplit(all: HpoTrial[], front: HpoTrial[]): { front: HpoTrial[]; others: HpoTrial[] } {
  const ids = new Set(front.map((t) => t.number));
  const done = all.filter((t) => t.state === 'complete' && t.values && t.values.length > 0);
  return {
    front: done.filter((t) => ids.has(t.number)).sort((a, b) => (a.values?.[0] ?? 0) - (b.values?.[0] ?? 0)),
    others: done.filter((t) => !ids.has(t.number)),
  };
}

/** Pareto front of two or three goals: front in colour, the rest muted; the third goal colours the dots. */
export function paretoFigure(
  all: HpoTrial[],
  front: HpoTrial[],
  objectives: HpoObjective[],
  labels: HpoPlotLabels,
): PlotlyFigure | null {
  if (objectives.length < 2) return null;
  const { front: f, others } = paretoSplit(all, front);
  if (f.length === 0 && others.length === 0) return null;
  const val = (t: HpoTrial, i: number) => t.values?.[i] ?? null;
  const third = objectives.length > 2;
  const hover = (t: HpoTrial) => `#${t.number}`;
  return {
    data: [
      {
        type: 'scatter',
        mode: 'markers',
        name: labels.others,
        x: others.map((t) => val(t, 0)),
        y: others.map((t) => val(t, 1)),
        text: others.map(hover),
        marker: { color: MUTED, size: 7, opacity: 0.6 },
      },
      {
        type: 'scatter',
        mode: third ? 'markers' : 'lines+markers',
        name: labels.front,
        x: f.map((t) => val(t, 0)),
        y: f.map((t) => val(t, 1)),
        text: f.map(hover),
        line: { color: PLOT_COLORS.reference, width: 1.5, shape: 'hv' },
        marker: third
          ? { color: f.map((t) => val(t, 2)), colorscale: 'Viridis', size: 10, showscale: true, colorbar: { title: { text: objectives[2]?.metric ?? '' } } }
          : { color: PLOT_COLORS.reference, size: 10 },
      },
    ],
    layout: {
      height: 340,
      margin: { l: 56, r: 16, t: 16, b: 44 },
      xaxis: { title: { text: objectives[0]?.metric ?? '' } },
      yaxis: { title: { text: objectives[1]?.metric ?? '' } },
      legend: { orientation: 'h', y: -0.25 },
    },
  };
}

// ---- parallel coordinates

export interface ParallelAxis {
  name: string;
  kind: 'numeric' | 'categorical';
  log: boolean;
  /** Numeric: the smallest and largest value. Categorical: 0 and the last index. */
  min: number;
  max: number;
  /** Categorical only: the values in axis order. */
  categories: string[];
}

export interface ParallelLine {
  number: number;
  state: string;
  /** Position of each axis in [0, 1] (0 = bottom), `null` where the trial has no value for it. */
  at: (number | null)[];
  /** 0..1 of the result among the lines (1 = best); `null` without a result. */
  score: number | null;
  best: boolean;
}

export interface ParallelModel {
  axes: ParallelAxis[];
  lines: ParallelLine[];
}

function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** Normalised polylines for the parallel-coordinates plot: one axis per setting plus the result. */
export function parallelModel(
  parallel: HpoAnalysis['parallel'],
  opts: { maximize: boolean; logParams?: string[] } = { maximize: true },
): ParallelModel {
  const rows: HpoParallelRow[] = parallel.rows;
  const logSet = new Set(opts.logParams ?? []);
  const names = [...parallel.params, '__result__'];
  const axes: ParallelAxis[] = names.map((name) => {
    const raw = name === '__result__' ? rows.map((r) => r.value) : rows.map((r) => r.params[name]);
    const present = raw.filter((v) => v !== null && v !== undefined);
    const nums = present.filter(isNum);
    if (present.length > 0 && nums.length === present.length) {
      const log = logSet.has(name) && nums.every((n) => n > 0);
      return { name, kind: 'numeric', log, min: Math.min(...nums), max: Math.max(...nums), categories: [] };
    }
    const categories = [...new Set(present.map((v) => String(v)))].sort();
    return { name, kind: 'categorical', log: false, min: 0, max: Math.max(0, categories.length - 1), categories };
  });
  const place = (axis: ParallelAxis, v: unknown): number | null => {
    if (v === null || v === undefined) return null;
    if (axis.kind === 'categorical') {
      const i = axis.categories.indexOf(String(v));
      return i < 0 ? null : axis.categories.length <= 1 ? 0.5 : i / (axis.categories.length - 1);
    }
    if (!isNum(v)) return null;
    const lo = axis.log ? Math.log10(axis.min) : axis.min;
    const hi = axis.log ? Math.log10(axis.max) : axis.max;
    const x = axis.log ? Math.log10(v) : v;
    return hi === lo ? 0.5 : (x - lo) / (hi - lo);
  };
  const results = rows.map((r) => r.value).filter(isNum);
  const lo = results.length ? Math.min(...results) : 0;
  const hi = results.length ? Math.max(...results) : 0;
  const bestValue = results.length ? (opts.maximize ? hi : lo) : null;
  const lines = rows.map((r): ParallelLine => {
    const at = axes.map((a) => place(a, a.name === '__result__' ? r.value : r.params[a.name]));
    const score = isNum(r.value) ? (hi === lo ? 1 : (opts.maximize ? r.value - lo : hi - r.value) / (hi - lo)) : null;
    return { number: r.number, state: r.state, at, score, best: isNum(r.value) && r.value === bestValue };
  });
  return { axes, lines };
}

/** Text of an axis end: the number, trimmed, or the category. */
export function axisEnd(axis: ParallelAxis, top: boolean): string {
  if (axis.kind === 'categorical') return axis.categories[top ? axis.categories.length - 1 : 0] ?? '';
  const v = top ? axis.max : axis.min;
  return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(3)));
}
