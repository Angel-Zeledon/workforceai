import { booleanFrom, numberFrom } from '@/lib/numberText';
import type {
  QueryAggFn,
  QueryColumn,
  QueryColumnType,
  QueryFilter,
  QueryFilterOp,
  QueryParamDef,
  QueryParamType,
  QuerySpec,
} from '@/api/queryTypes';

const QUOTED = /'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]/g;
const PLACEHOLDER = /(?<![:\w]):([A-Za-z_][A-Za-z0-9_]*)/g;

/** `:name` placeholders in the code of a query (not inside quotes), once each, in order of use. */
export function placeholdersIn(sql: string): string[] {
  const code = sql.replace(QUOTED, ' ');
  const seen: string[] = [];
  for (const m of code.matchAll(PLACEHOLDER)) {
    if (!seen.includes(m[1]!)) seen.push(m[1]!);
  }
  return seen;
}

/** Definitions for every placeholder of the text: existing ones are kept, new ones start as text. */
export function syncParams(defs: QueryParamDef[], sql: string): QueryParamDef[] {
  const names = placeholdersIn(sql);
  const kept = defs.filter((d) => names.includes(d.name));
  const added = names.filter((n) => !defs.some((d) => d.name === n)).map((name) => ({ name, type: 'text' as const }));
  return [...kept, ...added];
}

export const isListType = (t: QueryParamType): boolean => t.startsWith('list_');

/** The value to send for what was typed in a parameter box (`undefined` = blank, use the default). */
export function paramValue(def: QueryParamDef, raw: string): unknown {
  const text = raw.trim();
  if (text === '') return undefined;
  if (isListType(def.type)) {
    const items = raw
      .split(/[,\n]/)
      .map((s) => s.trim())
      .filter((s) => s !== '');
    return items;
  }
  if (def.type === 'boolean') return text.toLowerCase();
  // Text keeps its spaces; everything else is sent as typed and checked by the server.
  return def.type === 'text' ? raw : text;
}

/** What to show in a parameter box for its stored default. */
export function defaultText(def: QueryParamDef): string {
  const d = def.default;
  if (d === null || d === undefined) return '';
  if (Array.isArray(d)) return d.join(', ');
  return String(d);
}

export function collectParams(defs: QueryParamDef[], typed: Record<string, string>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const d of defs) {
    const v = paramValue(d, typed[d.name] ?? '');
    if (v !== undefined) out[d.name] = v;
  }
  return out;
}

export function isNumericType(t: QueryColumnType): boolean {
  return t === 'integer' || t === 'number';
}

export function cellText(v: unknown, format: (n: number) => string = String): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  if (typeof v === 'number') return format(v);
  return String(v);
}

// ------------------------------------------------------------- visual builder

export interface BuilderFilter {
  column: string;
  op: QueryFilterOp;
  value: string;
  value2: string;
  /** Name of a query parameter that supplies the value (overrides `value`). */
  param: string;
}

export interface BuilderState {
  table: string;
  columns: string[];
  aggregates: { fn: QueryAggFn; column: string; as: string }[];
  filters: BuilderFilter[];
  groupBy: string[];
  orderBy: { by: string; direction: 'asc' | 'desc' }[];
  limit: string;
}

export const emptyBuilder = (table = ''): BuilderState => ({
  table,
  columns: [],
  aggregates: [],
  filters: [],
  groupBy: [],
  orderBy: [],
  limit: '100',
});

export const FILTER_OPS: QueryFilterOp[] = [
  'eq',
  'ne',
  'gt',
  'gte',
  'lt',
  'lte',
  'in',
  'not_in',
  'between',
  'contains',
  'starts_with',
  'ends_with',
  'is_null',
  'not_null',
];

export const AGG_FUNCS: QueryAggFn[] = ['count', 'sum', 'avg', 'min', 'max', 'count_distinct'];

const typed = (raw: string, type: QueryColumnType | undefined): unknown => {
  if (type === 'integer' || type === 'number') {
    const n = numberFrom(raw);
    return n === null || Number.isNaN(n) ? raw : n;
  }
  if (type === 'boolean') return booleanFrom(raw) ?? raw;
  return raw;
};

/** Whether a filter with a column has a missing or unreadable value: it would silently match the wrong rows. */
export function badFilter(f: BuilderFilter, columns: QueryColumn[]): boolean {
  if (!f.column || f.op === 'is_null' || f.op === 'not_null' || f.param) return false;
  const type = columns.find((c) => c.name === f.column)?.type;
  const values =
    f.op === 'between' ? [f.value, f.value2] : f.op === 'in' || f.op === 'not_in' ? f.value.split(',').filter((v) => v.trim() !== '') : [f.value];
  if (!values.length || values.some((v) => v.trim() === '')) return true;
  if (type === 'integer' || type === 'number') return values.some((v) => Number.isNaN(numberFrom(v)));
  return type === 'boolean' && values.some((v) => booleanFrom(v) === null);
}

function filterValue(f: BuilderFilter, type: QueryColumnType | undefined): QueryFilter['value'] {
  if (f.op === 'is_null' || f.op === 'not_null') return undefined;
  if (f.param) return { param: f.param };
  if (f.op === 'in' || f.op === 'not_in') {
    return f.value
      .split(',')
      .map((s) => s.trim())
      .filter((s) => s !== '')
      .map((s) => typed(s, type));
  }
  if (f.op === 'between') return [typed(f.value, type), typed(f.value2, type)];
  return typed(f.value, type);
}

/** The spec the API compiles; incomplete filters (no column, no value) are left out. */
export function buildSpec(state: BuilderState, columns: QueryColumn[]): QuerySpec {
  const typeOf = (name: string) => columns.find((c) => c.name === name)?.type;
  const spec: QuerySpec = { table: state.table };
  if (state.columns.length) spec.columns = state.columns.map((name) => ({ name }));
  const aggs = state.aggregates.filter((a) => a.fn === 'count' || a.column);
  if (aggs.length) {
    spec.aggregates = aggs.map((a) => ({
      fn: a.fn,
      ...(a.column ? { column: a.column } : {}),
      ...(a.as.trim() ? { as: a.as.trim() } : {}),
    }));
  }
  const filters = state.filters
    .filter((f) => f.column && (f.op === 'is_null' || f.op === 'not_null' || f.param || f.value !== ''))
    .map((f) => ({ column: f.column, op: f.op, value: filterValue(f, typeOf(f.column)) }))
    .map((f) => (f.value === undefined ? { column: f.column, op: f.op } : f));
  if (filters.length) spec.filters = filters;
  if (state.groupBy.length) spec.group_by = state.groupBy;
  const order = state.orderBy.filter((o) => o.by);
  if (order.length) spec.order_by = order;
  const limit = Number.parseInt(state.limit, 10);
  if (Number.isFinite(limit) && limit > 0) spec.limit = limit;
  return spec;
}

/** Inverse of `buildSpec` for a saved visual query. */
export function stateFromSpec(spec: QuerySpec): BuilderState {
  return {
    table: spec.table,
    columns: (spec.columns ?? []).map((c) => c.name),
    aggregates: (spec.aggregates ?? []).map((a) => ({ fn: a.fn, column: a.column ?? '', as: a.as ?? '' })),
    filters: (spec.filters ?? []).map((f) => {
      const v = f.value;
      const isRef = !!v && typeof v === 'object' && !Array.isArray(v) && 'param' in v;
      const list = Array.isArray(v) ? v : [];
      return {
        column: f.column,
        op: f.op,
        param: isRef ? String((v as { param: string }).param) : '',
        value: isRef || v === undefined ? '' : f.op === 'between' ? String(list[0] ?? '') : Array.isArray(v) ? v.join(', ') : String(v),
        value2: f.op === 'between' ? String(list[1] ?? '') : '',
      };
    }),
    groupBy: spec.group_by ?? [],
    orderBy: spec.order_by ?? [],
    limit: String(spec.limit ?? 100),
  };
}
