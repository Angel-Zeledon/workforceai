/** Pure helpers of the tracking runs table: filter text, order_by, columns, grouping. */
import type { TrackingSearchRun } from '@/api/tracking';

export const ATTRIBUTE_COLUMNS = ['status', 'start_time', 'duration', 'user_id', 'run_id'] as const;
export const DEFAULT_COLUMNS = ['attributes.status', 'attributes.start_time', 'attributes.duration'];
export type AttributeKey = (typeof ATTRIBUTE_COLUMNS)[number] | 'run_name';
export const NAME_COLUMN = 'attributes.run_name';
export const STATUS_CHIPS = ['running', 'succeeded', 'failed', 'cancelled'] as const;
export const MAX_COMPARE = 20;

export type ColumnGroup = 'attributes' | 'params' | 'metrics' | 'tags';

export function splitColumn(id: string): { group: ColumnGroup; key: string } {
  const i = id.indexOf('.');
  return { group: id.slice(0, i) as ColumnGroup, key: id.slice(i + 1) };
}

/** A key as the filter language wants it: plain words bare, anything else in backticks. */
export function quoteKey(key: string): string {
  if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) return key;
  if (!key.includes('`')) return `\`${key}\``;
  return `"${key.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;
}

/** `metrics.val loss` -> ``metrics.`val loss` ``. */
export function columnField(id: string): string {
  const { group, key } = splitColumn(id);
  return `${group}.${quoteKey(key)}`;
}

export function quoteValue(v: string): string {
  return `'${v.replace(/\\/g, '\\\\').replace(/'/g, "\\'")}'`;
}

export interface FilterParts {
  text: string;
  statuses: readonly string[];
  onlyParents: boolean;
  /** Show only the nested runs of this run. */
  parentId?: string;
}

/** The typed filter plus the quick chips, joined with AND. */
export function buildFilter({ text, statuses, onlyParents, parentId }: FilterParts): string {
  const parts: string[] = [];
  if (text.trim()) parts.push(text.trim());
  if (statuses.length === 1) parts.push(`attributes.status = ${quoteValue(statuses[0]!)}`);
  else if (statuses.length > 1) parts.push(`attributes.status IN (${statuses.map(quoteValue).join(', ')})`);
  if (onlyParents) parts.push('attributes.parent_run_id IS NULL');
  if (parentId) parts.push(`attributes.parent_run_id = ${quoteValue(parentId)}`);
  return parts.join(' AND ');
}

export interface SortState {
  id: string;
  dir: 'asc' | 'desc';
}

export function orderBy(sort: SortState | null): string[] | undefined {
  return sort ? [`${columnField(sort.id)} ${sort.dir.toUpperCase()}`] : undefined;
}

/** Header click: ascending, then descending, then back to the server's default order. */
export function nextSort(cur: SortState | null, id: string): SortState | null {
  if (!cur || cur.id !== id) return { id, dir: 'asc' };
  return cur.dir === 'asc' ? { id, dir: 'desc' } : null;
}

export interface DiscoveredKeys {
  params: string[];
  metrics: string[];
  tags: string[];
}

export function discoverKeys(runs: readonly TrackingSearchRun[]): DiscoveredKeys {
  const p = new Set<string>();
  const m = new Set<string>();
  const t = new Set<string>();
  for (const r of runs) {
    Object.keys(r.params ?? {}).forEach((k) => p.add(k));
    Object.keys(r.metrics ?? {}).forEach((k) => m.add(k));
    Object.keys(r.tags ?? {}).forEach((k) => t.add(k));
  }
  const sorted = (s: Set<string>) => [...s].sort((a, b) => a.localeCompare(b));
  return { params: sorted(p), metrics: sorted(m), tags: sorted(t) };
}

/** Raw value of a run for a column id (undefined when the run has none). */
export function cellValue(run: TrackingSearchRun, id: string): string | number | null | undefined {
  const { group, key } = splitColumn(id);
  switch (group) {
    case 'params':
      return run.params?.[key];
    case 'tags':
      return run.tags?.[key];
    case 'metrics':
      return run.metrics?.[key];
    default:
      switch (key) {
        case 'status':
          return run.status;
        case 'start_time':
          return run.started_at;
        case 'duration':
          return run.duration_ms;
        case 'user_id':
          return run.created_by;
        case 'run_id':
          return run.id;
        case 'run_name':
          return run.name;
        default:
          return undefined;
      }
  }
}

export interface RunGroup {
  key: string;
  /** Runs without the grouping key land in the group whose key is the empty string. */
  runs: TrackingSearchRun[];
  /** Mean of the metric over the group's runs that have it. */
  mean: number | null;
}

export function groupRuns(runs: readonly TrackingSearchRun[], groupId: string, meanId: string | null): RunGroup[] {
  const order: string[] = [];
  const by = new Map<string, TrackingSearchRun[]>();
  for (const r of runs) {
    const v = cellValue(r, groupId);
    const k = v === undefined || v === null ? '' : String(v);
    if (!by.has(k)) {
      by.set(k, []);
      order.push(k);
    }
    by.get(k)!.push(r);
  }
  return order.map((key) => {
    const rs = by.get(key)!;
    const nums = meanId
      ? rs.map((r) => cellValue(r, meanId)).filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
      : [];
    return { key, runs: rs, mean: nums.length ? nums.reduce((a, b) => a + b, 0) / nums.length : null };
  });
}

export function loadColumns(storeKey: string): string[] {
  try {
    const raw = localStorage.getItem(storeKey);
    const v = raw ? (JSON.parse(raw) as unknown) : null;
    if (Array.isArray(v) && v.every((x) => typeof x === 'string' && x.includes('.'))) return v as string[];
  } catch {
    /* unreadable or blocked storage: use the defaults */
  }
  return DEFAULT_COLUMNS;
}

export function saveColumns(storeKey: string, cols: readonly string[]): void {
  try {
    localStorage.setItem(storeKey, JSON.stringify(cols));
  } catch {
    /* storage full or blocked: the choice just is not remembered */
  }
}
