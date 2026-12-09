/**
 * Query builder state <-> query plan, and a plan in plain words.
 *
 * The builder only writes plans the server accepts: one measure, at most one
 * "by" column, up to three filters. A plan outside that shape (several
 * groups, raw rows) opens read-only in the disclosure but not in the builder.
 */
import type {
  AskChartType,
  AskColumn,
  AskFilter,
  AskFn,
  AskKind,
  AskPart,
  AskPlan,
} from '@/api/askTypes';

export const MAX_BUILDER_FILTERS = 3;

export interface BuilderFilter {
  column: string;
  part: '' | AskPart;
  op: string;
  value: string;
}

export interface BuilderState {
  fn: AskFn;
  measure: string;
  by: string;
  /** Date part (date columns) or the number of bins ("bins:5") for a number column; '' = the value itself. */
  byHow: string;
  filters: BuilderFilter[];
  order: 'desc' | 'asc' | 'none';
  limit: number;
  chart: '' | AskChartType;
}

export const EMPTY_BUILDER: BuilderState = {
  fn: 'count',
  measure: '',
  by: '',
  byHow: '',
  filters: [],
  order: 'desc',
  limit: 20,
  chart: '',
};

export function emptyFilter(columns: AskColumn[]): BuilderFilter {
  const first = columns[0];
  return { column: first?.name ?? '', part: '', op: defaultOp(first?.kind), value: '' };
}

export function defaultOp(kind: AskKind | undefined): string {
  return kind === 'numeric' || kind === 'datetime' ? 'gte' : 'eq';
}

const NO_VALUE = new Set(['is_null', 'not_null']);

/** Operators that need no value box. */
export function opNeedsValue(op: string): boolean {
  return !NO_VALUE.has(op);
}

function scalar(kind: AskKind | 'part', raw: string): unknown {
  const v = raw.trim();
  if (kind === 'numeric' || kind === 'part') return Number(v);
  if (kind === 'boolean') return v === 'true';
  return v;
}

/** The value of one filter in the type the plan wants, or `undefined` when the box is not usable yet. */
export function filterValue(
  f: BuilderFilter,
  kind: AskKind,
): { ok: true; value: unknown } | { ok: false } {
  if (!opNeedsValue(f.op)) return { ok: true, value: undefined };
  const effective: AskKind | 'part' = f.part ? 'part' : kind;
  const raw = f.value.trim();
  if (!raw) return { ok: false };
  const parts = f.op === 'in' || f.op === 'not_in' || f.op === 'between' ? raw.split(',') : [raw];
  const values = parts.map((p) => p.trim()).filter((p) => p !== '');
  if (!values.length) return { ok: false };
  const typed = values.map((p) => scalar(effective, p));
  if (effective === 'numeric' || effective === 'part') {
    if (typed.some((n) => typeof n !== 'number' || !Number.isFinite(n))) return { ok: false };
  }
  if (f.op === 'between') return typed.length === 2 ? { ok: true, value: typed } : { ok: false };
  if (f.op === 'in' || f.op === 'not_in') return { ok: true, value: typed };
  return { ok: true, value: typed[0] };
}

/** The plan for the builder state, or `null` while it is incomplete. */
export function builderToPlan(s: BuilderState, columns: AskColumn[]): AskPlan | null {
  const byName = new Map(columns.map((c) => [c.name, c]));
  if (s.fn !== 'count' && !byName.has(s.measure)) return null;
  const filters: AskFilter[] = [];
  for (const f of s.filters) {
    const col = byName.get(f.column);
    if (!col) return null;
    const v = filterValue(f, col.kind);
    if (!v.ok) return null;
    const out: AskFilter = { column: f.column, op: f.op };
    if (f.part) out.part = f.part;
    if (v.value !== undefined) out.value = v.value;
    filters.push(out);
  }
  const alias = 'result';
  const plan: AskPlan = {
    filters,
    aggregations: [
      s.fn === 'count' && !s.measure
        ? { fn: 'count', as: alias }
        : { fn: s.fn, column: s.measure, as: alias },
    ],
    sort: s.order === 'none' ? [] : [{ by: alias, direction: s.order }],
    limit: s.limit,
  };
  if (s.by) {
    const col = byName.get(s.by);
    if (!col) return null;
    const g: { column: string; part?: AskPart; bins?: number } = { column: s.by };
    if (col.kind === 'datetime' && s.byHow) g.part = s.byHow as AskPart;
    if (col.kind === 'numeric' && s.byHow.startsWith('bins:')) g.bins = Number(s.byHow.slice(5));
    plan.group_by = [g];
    // Dates and bins read best in their natural order.
    if (g.part || g.bins) plan.sort = [];
  } else {
    plan.group_by = [];
  }
  if (s.chart) plan.chart = { type: s.chart };
  return plan;
}

/** Load a plan into the builder; `null` when it has a shape the builder cannot show. */
export function planToBuilder(plan: AskPlan | null): BuilderState | null {
  if (!plan || !plan.aggregations || plan.aggregations.length !== 1) return null;
  const groups = plan.group_by ?? [];
  if (groups.length > 1 || plan.filters.length > MAX_BUILDER_FILTERS) return null;
  const agg = plan.aggregations[0];
  if (agg.fn === 'metric') return null; // a defined metric is not a builder measure
  const g = groups[0];
  const filters: BuilderFilter[] = [];
  for (const f of plan.filters) {
    const v = f.value;
    filters.push({
      column: f.column,
      part: f.part ?? '',
      op: f.op,
      value: Array.isArray(v) ? v.join(', ') : v === undefined ? '' : String(v),
    });
  }
  const s = plan.sort[0];
  return {
    fn: agg.fn,
    measure: agg.column ?? '',
    by: g?.column ?? '',
    byHow: g?.part ?? (g?.bins ? `bins:${g.bins}` : ''),
    filters,
    order: s ? s.direction : 'none',
    limit: plan.limit,
    chart: plan.chart?.type ?? '',
  };
}

export function builderUsable(s: BuilderState): boolean {
  return s.fn === 'count' || s.measure !== '';
}

/** The plan as short plain steps, in the user's language. */
/** Translator with free-form keys (the keys are checked by the catalogue test). */
export type Translate = (key: string, options?: Record<string, unknown>) => string;

export function planSteps(plan: AskPlan, t: Translate): string[] {
  const steps: string[] = [];
  for (const f of plan.filters) {
    const column = f.part ? t('ask.step.part', { part: t(`ask.part.${f.part}`), column: f.column }) : f.column;
    const raw = f.value;
    const value = Array.isArray(raw) ? raw.join(', ') : raw === undefined ? '' : String(raw);
    steps.push(t('ask.step.filter', { column, op: t(`ask.op.${f.op}`), value }).trim());
  }
  if (plan.aggregations) {
    for (const a of plan.aggregations) {
      steps.push(t(`ask.step.fn.${a.fn}`, { column: a.column ?? t('ask.step.rows'), metric: a.metric ?? '' }));
    }
    const by = (plan.group_by ?? []).map((g) =>
      g.part
        ? t('ask.step.part', { part: t(`ask.part.${g.part}`), column: g.column })
        : g.bins
          ? t('ask.step.bins', { column: g.column, bins: g.bins })
          : g.column,
    );
    if (by.length) steps.push(t('ask.step.by', { columns: by.join(', ') }));
  } else if (plan.select) {
    steps.push(t('ask.step.show', { columns: plan.select.join(', ') }));
  }
  for (const s of plan.sort) {
    steps.push(t('ask.step.sort', { by: s.by, direction: t(`ask.direction.${s.direction}`) }));
  }
  steps.push(t('ask.step.limit', { count: plan.limit }));
  return steps;
}
