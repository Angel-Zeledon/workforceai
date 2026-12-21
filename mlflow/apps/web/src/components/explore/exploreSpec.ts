/**
 * Form state of the Explore page and its conversion to / from a pivot spec.
 *
 * The page never writes JSON by hand: every control edits this state and
 * `buildSpec` turns it into the strict spec the server validates. Pure
 * functions, so they are tested without a DOM.
 */
import { booleanFrom, numberFrom } from '@/lib/numberText';
import type { FieldKind, PivotColumn, PivotKind, PivotSpec } from '@/api/pivot';
import { isChartType, type ChartType } from './pivotChart';

export type Shape = 'none' | 'bucket' | 'part' | 'bins';
export type MeasureKind = 'fn' | 'ratio' | 'metric';

export interface DimState {
  column: string;
  shape: Shape;
  /** day | week | month | quarter | year (bucket), year..hour (part). */
  unit: string;
  bins: number;
  /** Empty string = keep every member. */
  topN: string;
  other: boolean;
}

export interface MeasureState {
  kind: MeasureKind;
  fn: string;
  column: string;
  metric: string;
  numerator: string;
  denominator: string;
}

export interface FilterState {
  column: string;
  op: string;
  value: string;
  value2: string;
}

export interface SegmentState {
  name: string;
  filters: FilterState[];
}

export interface ExploreState {
  kind: PivotKind;
  rows: DimState[];
  columns: DimState[];
  measures: MeasureState[];
  filters: FilterState[];
  percentOf: '' | 'row' | 'column' | 'total';
  totalRows: boolean;
  totalColumns: boolean;
  subtotals: boolean;
  segments: [SegmentState, SegmentState];
  entity: string;
  date: string;
  period: string;
  periods: number;
  cohortPercent: boolean;
  cohortValue: string;
  steps: SegmentState[];
  /** Chart type saved with the exploration ('' = the server's suggestion); only pivots and segment comparisons keep it. */
  chartType: '' | ChartType;
}

export const emptyDim = (column = ''): DimState => ({ column, shape: 'none', unit: '', bins: 10, topN: '', other: true });
export const emptyMeasure = (): MeasureState => ({
  kind: 'fn',
  fn: 'count',
  column: '',
  metric: '',
  numerator: '',
  denominator: '',
});
export const emptyFilter = (column = ''): FilterState => ({ column, op: 'eq', value: '', value2: '' });

export function initialState(): ExploreState {
  return {
    kind: 'pivot',
    rows: [],
    columns: [],
    measures: [emptyMeasure()],
    filters: [],
    percentOf: '',
    totalRows: true,
    totalColumns: true,
    subtotals: false,
    segments: [
      { name: 'A', filters: [] },
      { name: 'B', filters: [] },
    ],
    entity: '',
    date: '',
    period: 'month',
    periods: 6,
    cohortPercent: true,
    cohortValue: '',
    steps: [
      { name: '1', filters: [] },
      { name: '2', filters: [] },
    ],
    chartType: '',
  };
}

const NO_VALUE = new Set(['is_null', 'not_null']);

export const needsValue = (op: string): boolean => !NO_VALUE.has(op);

/** The typed text as the column's kind; `null` when it cannot be read as one. */
function scalar(kind: FieldKind, text: string): string | number | boolean | null {
  const t = text.trim();
  if (kind === 'numeric') {
    const n = numberFrom(t);
    return n === null || Number.isNaN(n) ? null : n;
  }
  if (kind === 'boolean') return booleanFrom(t);
  return t;
}

const kindOf = (columns: PivotColumn[], name: string): FieldKind =>
  columns.find((c) => c.name === name)?.kind ?? 'categorical';

/** A filter row as the server's filter object; `null` while it is incomplete. */
export function filterSpec(f: FilterState, columns: PivotColumn[]): Record<string, unknown> | null {
  if (!f.column || !f.op) return null;
  const kind = kindOf(columns, f.column);
  if (!needsValue(f.op)) return { column: f.column, op: f.op };
  if (f.op === 'between') {
    if (!f.value.trim() || !f.value2.trim()) return null;
    const ends = [scalar(kind, f.value), scalar(kind, f.value2)];
    return ends.includes(null) ? null : { column: f.column, op: f.op, value: ends };
  }
  if (f.op === 'in' || f.op === 'not_in') {
    const items = f.value
      .split(',')
      .map((x) => x.trim())
      .filter(Boolean);
    const values = items.map((x) => scalar(kind, x));
    if (!values.length || values.includes(null)) return null;
    return { column: f.column, op: f.op, value: values };
  }
  if (!f.value.trim()) return null;
  const v = scalar(kind, f.value);
  if (v === null) return null;
  return { column: f.column, op: f.op, value: v };
}

function filtersSpec(list: FilterState[], columns: PivotColumn[]): Record<string, unknown>[] {
  return list.map((f) => filterSpec(f, columns)).filter((x): x is Record<string, unknown> => x !== null);
}

function dimSpec(d: DimState): Record<string, unknown> {
  const out: Record<string, unknown> = { column: d.column };
  if (d.shape === 'bucket' && d.unit) out.bucket = d.unit;
  if (d.shape === 'part' && d.unit) out.part = d.unit;
  if (d.shape === 'bins') out.bins = d.bins;
  const n = Number(d.topN);
  if (d.topN.trim() && Number.isInteger(n) && n >= 1) {
    out.top_n = n;
    out.other = d.other;
  }
  return out;
}

function measureSpec(m: MeasureState): Record<string, unknown> | null {
  if (m.kind === 'metric') return m.metric ? { fn: 'metric', metric: m.metric } : null;
  if (m.kind === 'ratio') {
    if (!m.numerator || !m.denominator) return null;
    return {
      fn: 'ratio',
      numerator: { fn: 'sum', column: m.numerator },
      denominator: { fn: 'sum', column: m.denominator },
    };
  }
  if (m.fn === 'count' && !m.column) return { fn: 'count' };
  if (!m.column) return null;
  return { fn: m.fn, column: m.column };
}

/** A row with a column whose value is missing or unreadable: running without it would silently cover every row. */
const badFilter = (list: FilterState[], columns: PivotColumn[]): boolean =>
  list.some((f) => f.column !== '' && filterSpec(f, columns) === null);

/** Whether the state is complete enough to run, with the first missing piece as a key of `explore:missing.*`. */
export function missingPiece(s: ExploreState, columns: PivotColumn[]): string | null {
  if (!columns.length) return 'dataset';
  const filters = [
    s.filters,
    ...(s.kind === 'funnel' ? s.steps.map((st) => st.filters) : []),
    ...(s.kind === 'segment_compare' ? s.segments.map((g) => g.filters) : []),
  ];
  if (filters.some((list) => badFilter(list, columns))) return 'filterValue';
  if (s.kind === 'cohort') return !s.entity ? 'entity' : !s.date ? 'date' : null;
  if (s.kind === 'funnel') {
    if (!s.entity) return 'entity';
    return s.steps.every((st) => filtersSpec(st.filters, columns).length > 0) ? null : 'stepFilter';
  }
  if (!s.measures.length || s.measures.some((m) => measureSpec(m) === null)) return 'measure';
  if (s.kind === 'segment_compare') {
    if (!s.rows.length) return 'row';
    return s.segments.every((g) => g.name.trim()) ? null : 'segmentName';
  }
  if (!s.rows.length && !s.columns.length) return 'field';
  if (s.rows.some((d) => !d.column) || s.columns.some((d) => !d.column)) return 'field';
  return null;
}

/** The spec for the server. Call only when `missingPiece` is null. */
export function buildSpec(s: ExploreState, columns: PivotColumn[]): PivotSpec {
  const filters = filtersSpec(s.filters, columns);
  const measures = s.measures.map(measureSpec).filter((m): m is Record<string, unknown> => m !== null);
  if (s.kind === 'cohort') {
    const spec: PivotSpec = {
      kind: 'cohort',
      entity: s.entity,
      date: s.date,
      period: s.period,
      periods: s.periods,
      percent: s.cohortPercent,
      filters,
    };
    if (s.cohortValue) spec.value = { fn: 'sum', column: s.cohortValue };
    return spec;
  }
  if (s.kind === 'funnel') {
    const spec: PivotSpec = {
      kind: 'funnel',
      entity: s.entity,
      steps: s.steps.map((st) => ({ name: st.name.trim() || '-', filters: filtersSpec(st.filters, columns) })),
      filters,
    };
    if (s.date) spec.date = s.date;
    return spec;
  }
  if (s.kind === 'segment_compare') {
    const spec: PivotSpec = {
      kind: 'segment_compare',
      segments: s.segments.map((g) => ({ name: g.name.trim(), filters: filtersSpec(g.filters, columns) })),
      rows: s.rows.map(dimSpec),
      measures,
      filters,
    };
    if (s.chartType) spec.chart = { type: s.chartType };
    return spec;
  }
  const spec: PivotSpec = {
    kind: 'pivot',
    rows: s.rows.map(dimSpec),
    columns: s.columns.map(dimSpec),
    measures,
    filters,
    totals: { rows: s.totalRows, columns: s.totalColumns, subtotals: s.subtotals && s.rows.length > 1 },
  };
  if (s.percentOf) spec.percent_of = s.percentOf;
  if (s.chartType) spec.chart = { type: s.chartType };
  return spec;
}

// ---------------------------------------------------------------- spec -> state

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : {});
const arr = (v: unknown): Obj[] => (Array.isArray(v) ? v.map(obj) : []);
const str = (v: unknown, d = ''): string => (typeof v === 'string' ? v : d);

function dimState(raw: Obj): DimState {
  const d = emptyDim(str(raw.column));
  if (typeof raw.bucket === 'string') {
    d.shape = 'bucket';
    d.unit = raw.bucket;
  } else if (typeof raw.part === 'string') {
    d.shape = 'part';
    d.unit = raw.part;
  } else if (typeof raw.bins === 'number') {
    d.shape = 'bins';
    d.bins = raw.bins;
  }
  if (typeof raw.top_n === 'number') {
    d.topN = String(raw.top_n);
    d.other = raw.other !== false;
  }
  return d;
}

function measureState(raw: Obj): MeasureState {
  const m = emptyMeasure();
  if (raw.fn === 'metric') return { ...m, kind: 'metric', metric: str(raw.metric) };
  if (raw.fn === 'ratio') {
    return { ...m, kind: 'ratio', numerator: str(obj(raw.numerator).column), denominator: str(obj(raw.denominator).column) };
  }
  return { ...m, fn: str(raw.fn, 'count'), column: str(raw.column) };
}

export function filterState(raw: Obj): FilterState {
  const f = emptyFilter(str(raw.column));
  f.op = str(raw.op, 'eq');
  const v = raw.value;
  if (Array.isArray(v)) {
    f.value = String(v[0] ?? '');
    if (f.op === 'between') f.value2 = String(v[1] ?? '');
    else f.value = v.join(', ');
  } else if (v !== undefined && v !== null) f.value = String(v);
  return f;
}

/** Load a saved spec into the form. Unknown shapes fall back to the defaults. */
export function stateFromSpec(spec: PivotSpec): ExploreState {
  const s = initialState();
  const raw = obj(spec);
  const kind = str(raw.kind, 'pivot') as PivotKind;
  s.kind = kind;
  s.filters = arr(raw.filters).map(filterState);
  const ct = obj(raw.chart).type;
  if (kind !== 'cohort' && kind !== 'funnel' && isChartType(ct)) s.chartType = ct;
  if (kind === 'cohort') {
    s.entity = str(raw.entity);
    s.date = str(raw.date);
    s.period = str(raw.period, 'month');
    s.periods = typeof raw.periods === 'number' ? raw.periods : 6;
    s.cohortPercent = raw.percent !== false;
    s.cohortValue = str(obj(raw.value).column);
  } else if (kind === 'funnel') {
    s.entity = str(raw.entity);
    s.date = str(raw.date);
    const steps = arr(raw.steps).map((st) => ({ name: str(st.name), filters: arr(st.filters).map(filterState) }));
    if (steps.length >= 2) s.steps = steps;
  } else {
    s.rows = arr(raw.rows).map(dimState);
    s.measures = arr(raw.measures).map(measureState);
    if (!s.measures.length) s.measures = [emptyMeasure()];
    if (kind === 'segment_compare') {
      const segs = arr(raw.segments).map((g) => ({ name: str(g.name), filters: arr(g.filters).map(filterState) }));
      if (segs.length === 2) s.segments = [segs[0]!, segs[1]!];
    } else {
      s.columns = arr(raw.columns).map(dimState);
      const t = obj(raw.totals);
      s.totalRows = t.rows !== false;
      s.totalColumns = t.columns !== false;
      s.subtotals = t.subtotals === true;
      const p = raw.percent_of;
      s.percentOf = p === 'row' || p === 'column' || p === 'total' ? p : '';
    }
  }
  return s;
}
