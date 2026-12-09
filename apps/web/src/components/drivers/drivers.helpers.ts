/**
 * Pure helpers of the "why did it change" screens: the form draft, the request
 * body it builds, and small formatters.
 */

import type { MetricDefinition } from '@/api/metrics';
import type {
  DriversAgg,
  DriversBasis,
  DriversConfig,
  DriversSchema,
  DriversSegment,
  DriversUnit,
} from '@/api/types';
import { formatNumber, formatPercent } from '@/i18n/format';

/** How the number is measured: added up, averaged per row, or one column divided by another. */
export type MeasureKind = 'sum' | 'average' | 'ratio';

export type CompareMode = 'last_period' | 'trailing' | 'dates' | 'segments';

export interface DriversDraft {
  /** Slug of an approved metric definition to analyse instead of a column (`''` or absent: none). */
  definition?: string;
  /** A numeric column to add up, or `''` to count rows. */
  metricColumn: string;
  dateColumn: string;
  mode: CompareMode;
  unit: DriversUnit;
  /** What the "before" period is; `auto` = same period last year when there is a year of data. */
  basis: DriversBasis;
  measure: MeasureKind;
  /** The column a ratio divides by. */
  denominator: string;
  /** Quantity column of the price-volume-mix bridge (`''` = no bridge) and its product column. */
  pvmQuantity: string;
  pvmProduct: string;
  days: number;
  baselineFrom: string;
  baselineTo: string;
  currentFrom: string;
  currentTo: string;
  segmentColumn: string;
  baselineValue: string;
  currentValue: string;
  /** Empty means "let mlflow choose". */
  dimensions: string[];
  depth: number;
  /** Share of rows a segment needs, in percent. */
  minSupportPct: number;
}

/** Columns a caller would rather start with; ignored when the table does not offer them. */
export interface DraftPreference {
  metric?: string;
  date?: string;
}

export function defaultDraft(schema: DriversSchema, prefer?: DraftPreference): DriversDraft {
  const date =
    (prefer?.date && schema.date_columns.includes(prefer.date) ? prefer.date : undefined) ??
    schema.date_columns[0] ??
    '';
  const metric =
    (prefer?.metric && schema.metrics.includes(prefer.metric) ? prefer.metric : undefined) ??
    schema.metrics[0] ??
    '';
  const seg = schema.dimensions[0] ?? '';
  const values = schema.columns.find((c) => c.name === seg)?.values ?? [];
  return {
    metricColumn: metric,
    dateColumn: date,
    mode: date ? 'last_period' : 'segments',
    unit: 'month',
    basis: 'auto',
    measure: 'sum',
    denominator: schema.metrics.find((m) => m !== metric) ?? '',
    pvmQuantity: schema.quantity_columns?.find((q) => q !== metric) ?? '',
    pvmProduct: schema.product_columns?.[0] ?? '',
    days: 7,
    baselineFrom: '',
    baselineTo: '',
    currentFrom: '',
    currentTo: '',
    segmentColumn: seg,
    baselineValue: values[0] ?? '',
    currentValue: values[1] ?? '',
    dimensions: [],
    depth: 2,
    minSupportPct: 1,
  };
}

export type DraftIssue = 'date' | 'dates' | 'segments' | null;

export function draftIssue(d: DriversDraft): DraftIssue {
  if ((d.mode === 'last_period' || d.mode === 'trailing') && !d.dateColumn) return 'date';
  if (d.mode === 'dates') {
    if (!d.dateColumn) return 'date';
    if (!d.baselineFrom || !d.baselineTo || !d.currentFrom || !d.currentTo) return 'dates';
  }
  if (d.mode === 'segments') {
    if (!d.segmentColumn || !d.baselineValue || !d.currentValue) return 'segments';
    if (d.baselineValue === d.currentValue) return 'segments';
  }
  return null;
}

export function buildConfig(d: DriversDraft): DriversConfig {
  const ratio = d.metricColumn !== '' && d.measure !== 'sum';
  const agg: DriversAgg = ratio ? 'ratio' : d.metricColumn ? 'sum' : 'count';
  const metric: DriversConfig['metric'] = { column: d.metricColumn || null, agg };
  if (ratio && d.measure === 'ratio' && d.denominator && d.denominator !== d.metricColumn) {
    metric.denominator = d.denominator;
  }
  const pvm =
    agg === 'sum' && d.pvmQuantity && d.pvmQuantity !== d.metricColumn
      ? { quantity: d.pvmQuantity, product: d.pvmProduct || null }
      : null;
  const base = {
    metric: d.definition ? { column: null, agg: 'count' as DriversAgg } : metric,
    ...(d.definition ? { metric_definition: d.definition } : {}),
    ...(pvm && !d.definition ? { pvm } : {}),
    dimensions: d.dimensions.length ? d.dimensions : null,
    max_depth: d.depth,
    min_support: d.minSupportPct / 100,
    top: 10,
  };
  if (d.mode === 'segments') {
    return {
      ...base,
      date_column: null,
      compare: {
        mode: 'custom',
        baseline: { equals: { [d.segmentColumn]: d.baselineValue } },
        current: { equals: { [d.segmentColumn]: d.currentValue } },
      },
    };
  }
  if (d.mode === 'dates') {
    return {
      ...base,
      date_column: d.dateColumn,
      compare: {
        mode: 'custom',
        baseline: { date_from: d.baselineFrom, date_to: d.baselineTo },
        current: { date_from: d.currentFrom, date_to: d.currentTo },
      },
    };
  }
  return {
    ...base,
    date_column: d.dateColumn,
    compare:
      d.mode === 'trailing'
        ? { mode: 'trailing', days: d.days, ...(d.basis === 'year_ago' ? { basis: 'year_ago' as const } : {}) }
        : { mode: 'last_period', unit: d.unit, ...(d.basis === 'auto' ? {} : { basis: d.basis }) },
  };
}

/** The columns a ratio can divide by: every numeric column but the one being measured. */
export function ratioColumns(schema: DriversSchema, metricColumn: string): string[] {
  return schema.metrics.filter((m) => m !== metricColumn);
}

export function segmentLabel(seg: DriversSegment): string {
  return seg.conditions.map((c) => `${c.column} = ${c.value}`).join(' · ');
}

/** `+1,234` / `-1,234` (a real minus sign is not used: screen readers read "-" fine). */
export function signedNumber(n: number): string {
  const s = formatNumber(Math.abs(n), { maximumFractionDigits: Math.abs(n) >= 100 ? 0 : 2 });
  return (n > 0 ? '+' : n < 0 ? '-' : '') + s;
}

export function signedPercent(p: number | null): string {
  if (p === null) return '';
  return (p > 0 ? '+' : p < 0 ? '-' : '') + formatPercent(Math.abs(p), 1);
}

/** Position of a sentence reference (`segment:2`) as a 1-based table row, or null for `totals`. */
export function refRow(ref: string): number | null {
  const m = /^segment:(\d+)$/.exec(ref);
  return m ? Number(m[1]) + 1 : null;
}

/** Approved metric definitions the key-driver engine can break down (sums, counts, averages and ratios of sums). */
export function driverMetrics(items: MetricDefinition[]): MetricDefinition[] {
  const bySlug = new Map(items.map((m) => [m.slug, m]));
  const additive = (slug: string | null) => {
    const a = slug ? bySlug.get(slug)?.spec?.aggregation : undefined;
    return a === 'sum' || a === 'count';
  };
  return items.filter((m) => {
    if (m.status !== 'approved' || !m.spec) return false;
    const a = m.spec.aggregation;
    if (a === 'count_distinct') return false;
    if (a === 'ratio') return additive(m.spec.numerator) && additive(m.spec.denominator);
    return true;
  });
}
