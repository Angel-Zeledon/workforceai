/**
 * Display names for estimator ids ("lr" -> "Logistic Regression").
 *
 * The run/trial APIs only carry the raw engine id when a trial has no explicit
 * name, so the web app resolves it against the model catalogue
 * (`GET /describe/models`, one call per task, cached).
 */
import { useMemo } from 'react';
import { useQueries } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { describeApi } from '@/api/endpoints';
import type { TaskType } from '@/api/types';

const TASKS: TaskType[] = ['classification', 'regression', 'clustering', 'anomaly', 'time_series'];

/** Engine id of the reference trial (`BASELINE_MODEL_ID` / `BASELINE_NAME` in the API). */
const BASELINE_KEYS = new Set(['baseline', 'dummy']);

export interface ModelNameResolver {
  /** Human name for `id`; `name` (when it is not just the raw id) wins. */
  resolve: (id: string | null | undefined, name?: string | null) => string | null;
}

export function useModelNames(tasks: TaskType[] = TASKS): ModelNameResolver {
  const { t } = useTranslation('runs');
  const queries = useQueries({
    queries: tasks.map((task) => ({
      queryKey: ['describe', 'models', task],
      queryFn: () => describeApi.models(task),
      staleTime: 10 * 60 * 1000,
    })),
  });
  const stamp = queries.map((q) => q.dataUpdatedAt).join(',');
  const byId = useMemo(() => {
    const m = new Map<string, string>();
    for (const q of queries)
      for (const card of q.data ?? []) if (!m.has(card.id)) m.set(card.id, card.name);
    return m;
    // `queries` is a new array each render; the stamp tracks its content.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stamp]);
  return useMemo(
    () => ({
      resolve: (id, name) => {
        const raw = name ?? id;
        if (!raw) return null;
        if (BASELINE_KEYS.has(raw.toLowerCase()) && (!id || BASELINE_KEYS.has(id.toLowerCase())))
          return t('leaderboard.baselineName', { defaultValue: 'Baseline' });
        if (name && name !== id) return name;
        return byId.get(id ?? raw) ?? raw;
      },
    }),
    [byId, t],
  );
}
