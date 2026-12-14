/**
 * Text alternatives for Plotly charts (WCAG 1.1.1).
 *
 * Plotly renders SVG that screen readers cannot make sense of, so every
 * chart also gets a short prose summary and, where the traces are simple
 * enough, a data table. Both are derived from the figure JSON so they stay
 * in sync with what is drawn.
 */

import type { TFunction } from 'i18next';

import { formatNumber } from '@/i18n/format';

type Trace = Record<string, unknown>;
type Layout = Record<string, unknown>;

/** Rows kept in the "View as table" alternative; longer series are cut. */
export const MAX_TABLE_ROWS = 200;
/** Series described one by one in the summary; the rest are counted. */
export const MAX_SUMMARY_SERIES = 6;

export interface ChartTable {
  columns: string[];
  rows: string[][];
  /** Row count before truncation to MAX_TABLE_ROWS. */
  total: number;
}

export interface ChartTableHeaders {
  /** Header for the category / x column. */
  labelHeader?: string;
  /** Header for the value / y column. */
  valueHeader?: string;
}

const TYPED_ARRAYS: Record<string, (b: ArrayBuffer) => ArrayLike<number>> = {
  f8: (b) => new Float64Array(b),
  f4: (b) => new Float32Array(b),
  i4: (b) => new Int32Array(b),
  u4: (b) => new Uint32Array(b),
  i2: (b) => new Int16Array(b),
  u2: (b) => new Uint16Array(b),
  i1: (b) => new Int8Array(b),
  u1: (b) => new Uint8Array(b),
  u1c: (b) => new Uint8ClampedArray(b),
};

/**
 * Plotly.py >= 6 serialises numpy arrays as `{dtype, bdata[, shape]}`
 * (base64). Decode those, pass plain arrays through, reject the rest.
 */
export function toArray(value: unknown): unknown[] | null {
  if (Array.isArray(value)) return value;
  if (ArrayBuffer.isView(value) && !(value instanceof DataView)) {
    return Array.from(value as unknown as ArrayLike<number>);
  }
  if (value && typeof value === 'object') {
    const v = value as { dtype?: unknown; bdata?: unknown; shape?: unknown };
    if (typeof v.bdata === 'string' && typeof v.dtype === 'string') {
      const make = TYPED_ARRAYS[v.dtype];
      if (!make) return null;
      try {
        const bin = atob(v.bdata);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const flat = Array.from(make(bytes.buffer));
        const shape =
          typeof v.shape === 'string'
            ? v.shape.split(',').map((s) => Number(s.trim()))
            : Array.isArray(v.shape)
              ? (v.shape as number[])
              : null;
        if (shape && shape.length === 2 && shape[1]! > 0) {
          const cols = shape[1]!;
          const out: number[][] = [];
          for (let i = 0; i < flat.length; i += cols) out.push(flat.slice(i, i + cols));
          return out;
        }
        return flat;
      } catch {
        return null;
      }
    }
  }
  return null;
}

/** Plain text of a Plotly title (string or `{text}`), tags stripped. */
export function titleText(title: unknown): string {
  const raw =
    typeof title === 'string'
      ? title
      : title && typeof title === 'object' && typeof (title as { text?: unknown }).text === 'string'
        ? (title as { text: string }).text
        : '';
  return raw
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/<[^>]*>/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

function fmt(v: unknown): string {
  if (isNum(v)) return formatNumber(v, { maximumFractionDigits: 4 });
  if (v == null) return '';
  return String(v);
}

function axisFor(layout: Layout, trace: Trace, letter: 'x' | 'y'): Record<string, unknown> {
  const ref = trace[`${letter}axis`];
  const suffix = typeof ref === 'string' ? ref.slice(1) : '';
  const ax = layout[`${letter}axis${suffix}`];
  return ax && typeof ax === 'object' ? (ax as Record<string, unknown>) : {};
}

/** Map tick values to their tick text when the axis uses explicit ticks. */
function tickLabeller(axis: Record<string, unknown>): (v: unknown) => string {
  const vals = toArray(axis.tickvals);
  const text = toArray(axis.ticktext);
  if (!vals || !text || vals.length !== text.length) return fmt;
  const map = new Map<unknown, string>();
  vals.forEach((v, i) => map.set(v, String(text[i])));
  return (v) => map.get(v) ?? fmt(v);
}

/** Traces drawn only as decoration (bands, hidden) are left out. */
function isDescribable(trace: Trace): boolean {
  if (trace.visible === false || trace.visible === 'legendonly') return false;
  if (trace.hoverinfo === 'skip' || trace.hoverinfo === 'none') return false;
  return true;
}

interface Series {
  name: string;
  kind: 'pairs' | 'grid';
  /** For `pairs`: category / x label and numeric value. */
  pairs: Array<{ label: string; value: unknown }>;
  /** True when labels are categories (bars, pie) rather than a numeric axis. */
  categorical: boolean;
  /** For `grid`: dimensions and numeric range. */
  rows?: number;
  cols?: number;
  labelHeader: string;
  valueHeader: string;
}

function seriesOf(data: readonly Trace[], layout: Layout, t: TFunction<'runs'>): Series[] {
  const out: Series[] = [];
  const traces = data.filter(isDescribable);
  traces.forEach((trace, i) => {
    const type = typeof trace.type === 'string' ? trace.type : 'scatter';
    const fallbackName = (axisTitle: string) =>
      traces.length === 1 && axisTitle ? axisTitle : t('plot.seriesN', { n: i + 1 });
    const explicitName = typeof trace.name === 'string' && trace.name.trim() ? trace.name : '';

    if (type === 'pie' || type === 'funnelarea') {
      const labels = toArray(trace.labels) ?? [];
      const values = toArray(trace.values) ?? [];
      out.push({
        name: explicitName || fallbackName(''),
        kind: 'pairs',
        categorical: true,
        pairs: values.map((v, k) => ({ label: fmt(labels[k] ?? k + 1), value: v })),
        labelHeader: t('plot.colLabel'),
        valueHeader: t('plot.colValue'),
      });
      return;
    }

    const z = toArray(trace.z);
    if (z && z.length > 0 && Array.isArray(z[0])) {
      const flat = (z as unknown[][]).flat().filter(isNum);
      out.push({
        name: explicitName || fallbackName(''),
        kind: 'grid',
        categorical: false,
        rows: z.length,
        cols: (z[0] as unknown[]).length,
        pairs: flat.map((v) => ({ label: '', value: v })),
        labelHeader: '',
        valueHeader: '',
      });
      return;
    }

    const xAxis = axisFor(layout, trace, 'x');
    const yAxis = axisFor(layout, trace, 'y');
    const x = toArray(trace.x);
    const y = toArray(trace.y);
    const horizontal = trace.orientation === 'h';
    // Category axis / value axis: horizontal bars swap them.
    const labels = horizontal ? y : x;
    const values = horizontal ? x : y;
    const labelAxis = horizontal ? yAxis : xAxis;
    const valueAxis = horizontal ? xAxis : yAxis;
    const labelTitle = titleText(labelAxis.title);
    const valueTitle = titleText(valueAxis.title);

    if (!values && !labels) return;
    const vals = values ?? labels ?? [];
    const labelOf = tickLabeller(labelAxis);
    const pairs = vals.map((v, k) => ({
      label: values && labels ? labelOf(labels[k]) : fmt(k + 1),
      value: v,
    }));
    const categorical =
      type === 'bar' ||
      !!(labels && labels.some((l) => typeof l === 'string')) ||
      Array.isArray(labelAxis.ticktext);
    out.push({
      name: explicitName || fallbackName(valueTitle),
      kind: 'pairs',
      categorical,
      pairs,
      labelHeader: labelTitle || (categorical ? t('plot.colLabel') : t('plot.colX')),
      valueHeader: valueTitle || t('plot.colValue'),
    });
  });
  return out;
}

function describeSeries(s: Series, t: TFunction<'runs'>): string {
  const nums = s.pairs.map((p) => p.value).filter(isNum);
  if (s.kind === 'grid') {
    if (nums.length === 0) return t('plot.summaryGridEmpty', { name: s.name, rows: s.rows, cols: s.cols });
    return t('plot.summaryGrid', {
      name: s.name,
      rows: s.rows,
      cols: s.cols,
      min: fmt(Math.min(...nums)),
      max: fmt(Math.max(...nums)),
    });
  }
  const count = s.pairs.length;
  if (nums.length === 0) return t('plot.summaryPoints', { name: s.name, count });
  if (s.categorical) {
    let hi = -1;
    let lo = -1;
    s.pairs.forEach((p, k) => {
      if (!isNum(p.value)) return;
      if (hi < 0 || p.value > (s.pairs[hi]!.value as number)) hi = k;
      if (lo < 0 || p.value < (s.pairs[lo]!.value as number)) lo = k;
    });
    return t('plot.summaryCategories', {
      name: s.name,
      count,
      maxLabel: s.pairs[hi]!.label,
      max: fmt(s.pairs[hi]!.value),
      minLabel: s.pairs[lo]!.label,
      min: fmt(s.pairs[lo]!.value),
    });
  }
  return t('plot.summaryTrend', {
    name: s.name,
    count,
    min: fmt(Math.min(...nums)),
    max: fmt(Math.max(...nums)),
    last: fmt(nums[nums.length - 1]),
  });
}

/**
 * One short paragraph: what the chart is and, per series, its size and
 * range (bars and pies also name their highest and lowest category).
 */
export function summarizeFigure(
  data: readonly Trace[] | undefined | null,
  layout: Layout | undefined | null,
  t: TFunction<'runs'>,
  title?: string,
): string {
  const name = title || titleText(layout?.title) || t('plot.untitled');
  const series = seriesOf(data ?? [], layout ?? {}, t);
  if (series.length === 0) return t('plot.summaryNoData', { title: name });
  const parts = [t('plot.summaryIntro', { title: name, count: series.length })];
  for (const s of series.slice(0, MAX_SUMMARY_SERIES)) parts.push(describeSeries(s, t));
  if (series.length > MAX_SUMMARY_SERIES) {
    parts.push(t('plot.summaryMore', { count: series.length - MAX_SUMMARY_SERIES }));
  }
  return parts.join(' ');
}

/**
 * Long-format table of the chart's points, or null when the traces are not
 * tabular (grids such as heatmaps are summarised only).
 */
export function figureToTable(
  data: readonly Trace[] | undefined | null,
  layout: Layout | undefined | null,
  t: TFunction<'runs'>,
  headers: ChartTableHeaders = {},
): ChartTable | null {
  const series = seriesOf(data ?? [], layout ?? {}, t).filter(
    (s) => s.kind === 'pairs' && s.pairs.length > 0,
  );
  if (series.length === 0) return null;
  const first = series[0]!;
  const labelHeader = headers.labelHeader ?? first.labelHeader;
  const valueHeader = headers.valueHeader ?? first.valueHeader;
  const multi = series.length > 1;
  const columns = multi
    ? [t('plot.colSeries'), labelHeader, valueHeader]
    : [labelHeader, valueHeader];
  const all: string[][] = [];
  for (const s of series) {
    for (const p of s.pairs) {
      const row = [p.label, fmt(p.value)];
      all.push(multi ? [s.name, ...row] : row);
    }
  }
  return { columns, rows: all.slice(0, MAX_TABLE_ROWS), total: all.length };
}
