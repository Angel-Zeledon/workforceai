/**
 * Deep link into Explore from elsewhere (a dashboard drill): `?dataset=<id>&filter=<column>:<value>`,
 * the filter repeatable. Each filter becomes an equality filter; only the first ":" separates the
 * column from the value, so values may contain colons (times, urls).
 */
import { emptyFilter, type FilterState } from './exploreSpec';

export interface Handoff {
  dataset: string;
  filters: FilterState[];
}

export function parseHandoff(search: URLSearchParams): Handoff {
  const filters: FilterState[] = [];
  for (const raw of search.getAll('filter')) {
    const at = raw.indexOf(':');
    if (at <= 0) continue;
    const column = raw.slice(0, at).trim();
    const value = raw.slice(at + 1);
    if (!column || value === '') continue;
    filters.push({ ...emptyFilter(column), op: 'eq', value });
  }
  return { dataset: search.get('dataset')?.trim() ?? '', filters: filters.slice(0, 8) };
}

/** The link to open a dataset in Explore with equality filters (the inverse of `parseHandoff`). */
export function handoffPath(wsId: string, dataset: string, filters: Array<{ column: string; value: string }>): string {
  const q = new URLSearchParams({ dataset });
  for (const f of filters) q.append('filter', `${f.column}:${f.value}`);
  return `/workspaces/${wsId}/explore?${q.toString()}`;
}
