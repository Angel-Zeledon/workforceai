/** Sweep helpers: how many points an axes setup makes, and the chart of an output metric. */
import type { HeatmapBlock, PlotBlock, SweepAxis, SweepDetail, SweepMethod } from '@/api/science';

export function axisCount(a: SweepAxis): number {
  if (a.mode === 'values') return a.values?.length ?? 0;
  return Math.max(0, Math.floor(a.count ?? 0));
}

/** grid: product of the axes; the other methods draw `samples` points. */
export function estimatePoints(method: SweepMethod, axes: SweepAxis[], samples: number): number {
  if (axes.length === 0) return 0;
  if (method !== 'grid') return Math.max(0, Math.floor(samples));
  return axes.reduce((n, a) => n * axisCount(a), 1);
}

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

export type SweepChart = { kind: 'plot'; block: PlotBlock } | { kind: 'heatmap'; block: HeatmapBlock } | null;

/** One axis: output metric vs the param (line). Two grid axes: heatmap. Otherwise a scatter of the first axis. */
export function sweepChart(s: SweepDetail, metric: string | null): SweepChart {
  if (!metric || s.axes.length === 0) return null;
  const done = s.points.filter((p) => p.status === 'succeeded' && isNum(p.metrics?.[metric]));
  if (done.length === 0) return null;
  const a0 = s.axes[0]!;
  if (s.axes.length >= 2 && s.method === 'grid') {
    const a1 = s.axes[1]!;
    const xs = [...new Set(done.map((p) => p.params[a0.param]).filter(isNum))].sort((a, b) => a - b);
    const ys = [...new Set(done.map((p) => p.params[a1.param]).filter(isNum))].sort((a, b) => a - b);
    const z = ys.map(() => xs.map(() => NaN));
    for (const p of done) {
      const xi = xs.indexOf(p.params[a0.param] as number);
      const yi = ys.indexOf(p.params[a1.param] as number);
      if (xi >= 0 && yi >= 0) z[yi]![xi] = p.metrics[metric]!;
    }
    return { kind: 'heatmap', block: { type: 'heatmap', title: metric, z, x: xs, y: ys, x_label: a0.param, y_label: a1.param } };
  }
  const pts = done
    .map((p) => ({ x: p.params[a0.param], y: p.metrics[metric]! }))
    .filter((p): p is { x: number; y: number } => isNum(p.x))
    .sort((a, b) => a.x - b.x);
  const grid = s.axes.length === 1 && s.method === 'grid';
  return {
    kind: 'plot',
    block: {
      type: 'plot',
      title: metric,
      series: [{ name: metric, kind: grid ? 'line' : 'scatter', x: pts.map((p) => p.x), y: pts.map((p) => p.y) }],
      x_label: a0.param,
      y_label: metric,
      x_log: a0.mode === 'log',
    },
  };
}
