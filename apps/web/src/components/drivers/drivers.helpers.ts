/**
 * Pure helpers of the "why did it change" screens: the form draft, the request
 * body it builds, and small formatters.
 */

import type {
  DriversAgg,
  DriversConfig,
  DriversSchema,
  DriversSegment,
  DriversUnit,
} from '@/api/types';
import { formatNumber, formatPercent } from '@/i18n/format';

export type CompareMode = 'last_period' | 'trailing' | 'dates' | 'segments';

export interface DriversDraft {
  /** A numeric column to add up, or `''` to count rows. */
  metricColumn: string;
  dateColumn: string;
  mode: CompareMode;
  unit: DriversUnit;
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

export function defaultDraft(schema: DriversSchema): DriversDraft {
  const date = schema.date_columns[0] ?? '';
  const seg = schema.dimensions[0] ?? '';
  const values = schema.columns.find((c) => c.name === seg)?.values ?? [];
  return {
    metricColumn: schema.metrics[0] ?? '',
    dateColumn: date,
    mode: date ? 'last_period' : 'segments',
    unit: 'month',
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
  const agg: DriversAgg = d.metricColumn ? 'sum' : 'count';
  const base = {
    metric: { column: d.metricColumn || null, agg },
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
      d.mode === 'trailing' ? { mode: 'trailing', days: d.days } : { mode: 'last_period', unit: d.unit },
  };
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
