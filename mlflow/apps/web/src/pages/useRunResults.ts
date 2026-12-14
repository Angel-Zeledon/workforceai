/**
 * Run page data shared by the header and the Leaderboard / Compare tabs, and
 * the small helpers the run page needs (default tab, forecast summary).
 */
import { ensembleTrialName } from '@/components/ensembles/ensembleText';
import { useEffect, useMemo, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { describeApi, experimentsApi, pipelineSpecsApi, runsApi } from '@/api/endpoints';
import type { TaskType } from '@/api/types';
import {
  isLowerBetter,
  pickBest,
  resolveRanking,
  sortByServerRank,
  sortTrials,
  type ResultTrial,
} from './runResults.helpers';

/** `?tab=` values of the run page (old sibling URLs redirect here). */
export type RunTabId = 'leaderboard' | 'compare' | 'charts' | 'log' | 'comments' | 'forecast' | 'images' | 'text' | 'diff';

/** Queued or running: the run row and its trials keep polling. */
export function isRunPending(status: string | undefined): boolean {
  return status === 'queued' || status === 'running';
}

interface RunSnapshot {
  task?: TaskType;
  sklearn_dataset?: string;
  plan_params?: Record<string, unknown> | null;
  setup_params?: {
    fh?: number;
    fold?: number;
    fold_strategy?: string;
    _time_index?: string;
  } | null;
}

/**
 * Everything the run page derives from the run and its trials: the ranking,
 * the best model and display names. Shared by the header (Deploy best model,
 * meta line) and the Leaderboard / Compare tabs; the queries use the same
 * keys everywhere, so nothing is fetched twice.
 */
export function useRunResults(runId: string) {
  const qc = useQueryClient();
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
    refetchInterval: (q) => (isRunPending(q.state.data?.status) ? 2000 : false),
  });
  const status = run.data?.status;
  const runPending = isRunPending(status);
  const trials = useQuery({
    queryKey: ['runs', runId, 'trials'],
    queryFn: () => runsApi.trials(runId),
    enabled: !!runId,
    refetchInterval: (q) =>
      runPending ||
      q.state.data?.items.some((t) => t.status === 'running' || t.status === 'queued')
        ? 4000
        : false,
  });
  // The last trial rows land with the terminal status: refresh them once.
  const prevStatus = useRef(status);
  useEffect(() => {
    if (isRunPending(prevStatus.current) && status && !isRunPending(status)) {
      void qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'], exact: true });
    }
    prevStatus.current = status;
  }, [status, runId, qc]);

  const experiment = useQuery({
    queryKey: ['experiments', run.data?.project_id, run.data?.experiment_id],
    queryFn: () => experimentsApi.get(run.data!.project_id!, run.data!.experiment_id),
    enabled: !!run.data?.project_id,
  });

  const specId = run.data?.pipeline_spec_id ?? null;
  const spec = useQuery({
    queryKey: ['pipeline-specs', specId],
    queryFn: () => pipelineSpecsApi.get(specId!),
    enabled: !!specId,
  });

  const snap = (run.data?.snapshot ?? {}) as RunSnapshot;
  const planParams = snap.plan_params ?? null;
  const task = (snap.task ?? experiment.data?.task) as TaskType | undefined;
  const models = useQuery({
    queryKey: ['describe', 'models', task],
    queryFn: () => describeApi.models(task!),
    enabled: !!task,
    staleTime: 10 * 60 * 1000,
  });
  const metricCards = useQuery({
    queryKey: ['describe', 'metrics', task],
    queryFn: () => describeApi.metrics(task!),
    enabled: !!task,
    staleTime: 10 * 60 * 1000,
  });
  const cards = metricCards.data;

  const modelList = models.data;
  const { t: tr } = useTranslation('runs');
  const nameOf = useMemo(
    // `plain`: the caller shows the recipe as a chip, so the name leaves it out.
    () => (t: ResultTrial, plain = false) => {
      if (t.is_baseline) return tr('leaderboard.baselineName');
      // Blend / stack names are composed in the interface language (the stored one is English).
      const composed = ensembleTrialName(
        tr,
        t,
        (id) => (modelList ?? []).find((m) => m.id === id)?.name ?? id,
      );
      if (composed) return composed;
      const catalogue = (modelList ?? []).find((m) => m.id === t.model_id)?.name;
      // `knn@auto`, `lr@robust`: the algorithm's name, then its recipe in brackets.
      if (t.name && t.name.includes('@') && t.recipe && t.recipe.mode !== 'members') {
        const recipe =
          t.recipe.mode === 'base'
            ? tr('recipes.base')
            : t.recipe.mode === 'auto'
              ? tr('recipes.auto')
              : (t.recipe.name ?? t.name.split('@')[1]);
        if (plain) return catalogue ?? t.name.split('@')[0]!;
        return `${catalogue ?? t.name.split('@')[0]} (${recipe})`;
      }
      // The API falls back to the raw estimator id when a trial has no name.
      return t.name && t.name !== t.model_id ? t.name : (catalogue ?? t.name ?? t.model_id);
    },
    [modelList, tr],
  );

  const items = useMemo(() => (trials.data?.items ?? []) as ResultTrial[], [trials.data]);
  const metricKeys = useMemo(() => {
    const keys: string[] = [];
    for (const t of items)
      for (const k of Object.keys(t.metrics)) if (!keys.includes(k)) keys.push(k);
    return keys;
  }, [items]);
  const specSort = spec.data?.model_selection?.sort;
  const rankedBy = run.data?.ranked_by ?? null;
  const ranking = useMemo(
    () => resolveRanking({ keys: metricKeys, trials: items, task, specSort, planParams, rankedBy }),
    [metricKeys, items, task, specSort, planParams, rankedBy],
  );
  const primary = ranking.metric;
  const byServerRank = ranking.source === 'server-rank';

  // No metric ranks these models (anomaly detection): none is "the best".
  const unranked = byServerRank ? !ranking.engineMetric : !primary;

  const contenders = useMemo(() => items.filter((t) => !t.is_baseline), [items]);
  const best = byServerRank
    ? (sortByServerRank(contenders).find((t) => t.status === 'succeeded' && t.rank != null) ?? null)
    : primary
      ? pickBest(contenders, primary, isLowerBetter(primary, cards))
      : null;

  /** Leaderboard order before the user sorts a column. */
  const ranked = useMemo(() => {
    if (byServerRank) return sortByServerRank(items);
    if (!primary) return items;
    return sortTrials(items, primary, isLowerBetter(primary, cards));
  }, [items, primary, byServerRank, cards]);

  const r = run.data;
  const trainAgainPath =
    r?.workspace_id && r.project_id && r.pipeline_spec_id
      ? `/workspaces/${r.workspace_id}/projects/${r.project_id}/pipeline-studio/${r.pipeline_spec_id}`
      : null;

  return {
    runId,
    run,
    trials,
    experiment,
    spec,
    snap,
    task,
    cards,
    nameOf,
    items,
    metricKeys,
    primary,
    engineMetric: ranking.engineMetric ?? null,
    byServerRank,
    unranked,
    best,
    ranked,
    trainAgainPath,
  };
}

export type RunResultsData = ReturnType<typeof useRunResults>;

/** The tab shown without `?tab=`: what the user needs in this state. */
export function defaultRunTab(status: string | undefined): RunTabId {
  return status && (isRunPending(status) || status === 'failed') ? 'log' : 'leaderboard';
}

/** "Horizon 12 · 3 expanding folds" from the run's recorded setup params. */
export function forecastSummary(
  setup: { fh?: number; fold?: number; fold_strategy?: string } | null | undefined,
  t: TFunction<'runs'>,
): string | null {
  if (setup?.fh == null) return null;
  if (setup.fold == null) return t('runResults.horizon', { fh: setup.fh });
  return setup.fold_strategy
    ? t('runResults.horizonFoldsKind', {
        fh: setup.fh,
        count: setup.fold,
        strategy: setup.fold_strategy,
      })
    : t('runResults.horizonFolds', { fh: setup.fh, count: setup.fold });
}
