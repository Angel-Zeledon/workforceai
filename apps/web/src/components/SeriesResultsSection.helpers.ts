import type { SeriesResults } from '@/api/types';

/** The metrics worth a column: MASE first, then the scale-dependent ones. */
export function seriesMetricColumns(results: SeriesResults): string[] {
  const seen = new Set<string>();
  for (const r of results.rows) for (const k of Object.keys(r.metrics ?? {})) seen.add(k);
  return ['MASE', 'MAE', 'RMSE'].filter((m) => seen.has(m));
}
