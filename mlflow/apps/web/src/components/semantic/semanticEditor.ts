/**
 * Pure helpers of the semantic-model editor: column roles, measure filters, and the translation
 * between a query request and the preview builder. No DOM; tested directly.
 */
import type { PivotColumn } from '@/api/pivot';
import type {
  SemanticColumn,
  SemanticDimension,
  SemanticEntity,
  SemanticFilter,
  SemanticLevel,
  SemanticQuery,
  SemanticRole,
} from '@/api/semantic';
import { filterSpec, filterState, type FilterState } from '@/components/explore/exploreSpec';

export const MAX_ENTITY_COLUMNS = 80;

export type ColumnKind = 'numeric' | 'categorical' | 'boolean' | 'datetime';

/** The role a column gets when nothing is said (the server's default). */
export const defaultRole = (kind: string): SemanticRole => (kind === 'numeric' ? 'measure' : kind === 'datetime' ? 'date' : 'dimension');

/** A measure column must be numeric and a date column a datetime one; dimension and key fit anything. */
export const roleFits = (role: SemanticRole, kind: string): boolean =>
  !((role === 'measure' && kind !== 'numeric') || (role === 'date' && kind !== 'datetime'));

export const rolesFor = (kind: string, all: SemanticRole[]): SemanticRole[] => all.filter((r) => roleFits(r, kind));

export interface SchemaColumn {
  name: string;
  kind: string;
}

/** Every column of the data source with its default role: what "set column roles" starts from. */
export function seedColumns(schema: SchemaColumn[]): SemanticColumn[] {
  return schema.slice(0, MAX_ENTITY_COLUMNS).map((c) => ({ name: c.name, role: defaultRole(c.kind), label: null, hidden: false }));
}

/** Columns of the data source not yet listed on the entity. */
export const unlistedColumns = (entity: SemanticEntity, schema: SchemaColumn[]): SchemaColumn[] => {
  const have = new Set((entity.columns ?? []).map((c) => c.name));
  return schema.filter((c) => !have.has(c.name));
};

export function updateColumn(entity: SemanticEntity, name: string, change: Partial<SemanticColumn>): SemanticEntity {
  return { ...entity, columns: (entity.columns ?? []).map((c) => (c.name === name ? { ...c, ...change } : c)) };
}

export function addColumn(entity: SemanticEntity, col: SchemaColumn): SemanticEntity {
  if ((entity.columns ?? []).length >= MAX_ENTITY_COLUMNS || (entity.columns ?? []).some((c) => c.name === col.name)) return entity;
  return { ...entity, columns: [...(entity.columns ?? []), { name: col.name, role: defaultRole(col.kind), label: null, hidden: false }] };
}

export function removeColumn(entity: SemanticEntity, name: string): SemanticEntity {
  return { ...entity, columns: (entity.columns ?? []).filter((c) => c.name !== name) };
}

/** Roles that no longer fit their column (the schema changed): shown as a warning before the server refuses. */
export function misfits(entity: SemanticEntity, schema: SchemaColumn[]): string[] {
  const kind = new Map(schema.map((c) => [c.name, c.kind]));
  return (entity.columns ?? []).filter((c) => kind.has(c.name) && !roleFits(c.role, kind.get(c.name)!)).map((c) => c.name);
}

// ------------------------------------------------------------------ measure filters

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

/** Filters the editor can show (plain column filters) and the ones it keeps untouched (date-part filters). */
export function splitFilters(raw: unknown[] | undefined): { editable: FilterState[]; kept: unknown[] } {
  const editable: FilterState[] = [];
  const kept: unknown[] = [];
  for (const f of raw ?? []) {
    if (isObj(f) && !f.part && typeof f.column === 'string') editable.push(filterState(f));
    else kept.push(f);
  }
  return { editable, kept };
}

/** The measure's `filters` list from the editor rows; incomplete rows are left out. */
export function joinFilters(editable: FilterState[], kept: unknown[], columns: PivotColumn[]): SemanticFilter[] {
  const built = editable.map((f) => filterSpec(f, columns)).filter((x): x is Record<string, unknown> => x !== null) as unknown as SemanticFilter[];
  return [...(kept as SemanticFilter[]), ...built];
}

/** One readable line per filter: `region = north`. */
export function describeFilter(f: { column?: unknown; op?: unknown; value?: unknown; entity?: unknown }): string {
  const col = `${f.entity ? `${String(f.entity)}.` : ''}${String(f.column ?? '')}`;
  const v = f.value;
  const val = Array.isArray(v) ? v.join(f.op === 'between' ? ' .. ' : ', ') : v === undefined || v === null ? '' : String(v);
  return `${col} ${String(f.op ?? '')}${val ? ` ${val}` : ''}`.trim();
}

// ------------------------------------------------------------------ request <-> builder

export interface BuilderRest {
  /** Dimensions the one-dimension builder cannot show (second dimension, hierarchies). */
  dimensions: SemanticDimension[];
  filters: NonNullable<SemanticQuery['filters']>;
  order: NonNullable<SemanticQuery['order']>;
  limit?: number;
}

export interface BuilderState {
  picked: string[];
  /** `entity|column` of the one date or category dimension, '' for a single total. */
  dim: string;
  level: SemanticLevel;
  rest: BuilderRest;
}

export const EMPTY_REST: BuilderRest = { dimensions: [], filters: [], order: [] };

export const LEVELS_LIST: SemanticLevel[] = ['year', 'quarter', 'month', 'day'];

/** A request (typed or proposed by the question box) as builder state; what the builder cannot show goes to `rest`. */
export function splitRequest(req: SemanticQuery): BuilderState {
  const dims = req.dimensions ?? [];
  const first = dims[0];
  const simple = first && first.entity && first.column && !first.hierarchy;
  return {
    picked: [...(req.measures ?? [])],
    dim: simple ? `${first.entity}|${first.column}` : '',
    level: (simple && first.level) || 'month',
    rest: {
      dimensions: simple ? dims.slice(1) : dims,
      filters: req.filters ?? [],
      order: req.order ?? [],
      ...(req.limit ? { limit: req.limit } : {}),
    },
  };
}

/** The request the builder sends: its measure and dimension picks plus what came with the question. */
export function joinRequest(b: BuilderState, isDate: boolean): SemanticQuery {
  const dimensions: SemanticDimension[] = [];
  if (b.dim) {
    const [entity, column] = b.dim.split('|');
    dimensions.push({ entity, column, ...(isDate ? { level: b.level } : {}) });
  }
  dimensions.push(...b.rest.dimensions);
  const q: SemanticQuery = { measures: b.picked, dimensions, limit: b.rest.limit ?? 200 };
  if (b.rest.filters.length) q.filters = b.rest.filters;
  if (b.rest.order.length) q.order = b.rest.order;
  return q;
}

/** A request in words, line by line, with the model's labels where it has them. */
export function describeRequest(
  req: SemanticQuery,
  labels: { measures: Record<string, string>; hierarchies?: Record<string, string> },
  words: { measures: string; groupBy: string; filters: string; order: string; limit: string; asc: string; desc: string },
): string[] {
  const out: string[] = [];
  out.push(`${words.measures}: ${(req.measures ?? []).map((m) => labels.measures[m] ?? m).join(', ')}`);
  const dims = (req.dimensions ?? []).map((d) =>
    d.hierarchy ? `${labels.hierarchies?.[d.hierarchy] ?? d.hierarchy}${d.level ? ` (${d.level})` : ''}` : `${d.entity}.${d.column}${d.level ? ` (${d.level})` : ''}`,
  );
  if (dims.length) out.push(`${words.groupBy}: ${dims.join(', ')}`);
  if (req.filters?.length) out.push(`${words.filters}: ${req.filters.map(describeFilter).join('; ')}`);
  if (req.order?.length) out.push(`${words.order}: ${req.order.map((o) => `${labels.measures[o.by] ?? o.by} ${o.direction === 'desc' ? words.desc : words.asc}`).join(', ')}`);
  if (req.limit) out.push(`${words.limit}: ${req.limit}`);
  return out;
}
