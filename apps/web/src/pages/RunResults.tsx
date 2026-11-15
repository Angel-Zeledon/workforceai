/**
 * Results screen for a training run: best-model highlight, sortable
 * leaderboard (metrics, training time, model size) and failed-trial errors.
 */

import { Fragment, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  FileText,
  Info,
  Loader2,
  RotateCcw,
  Trophy,
  XCircle,
} from 'lucide-react';
import { describeApi, experimentsApi, pipelineSpecsApi, runsApi } from '@/api/endpoints';
import type { EnsembleKind, TaskType } from '@/api/types';
import { AnomalyScoreCard } from '@/components/AnomalyScoreCard';
import { NO_DATE_NOTICE_KEY } from '@/components/ForecastSettings.helpers';
import { DeployExportPanel } from '@/components/deploy/DeployExportPanel';
import { EnsembleActionBar, EnsembleDialog } from '@/components/ensembles/EnsembleActions';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import {
  formatBytes,
  formatDuration,
  formatMetric,
  isLowerBetter,
  pickBest,
  resolveRanking,
  sortByServerRank,
  sortTrials,
  type ResultTrial,
} from './runResults.helpers';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { Tabs } from '@/components/ui/Tabs';
import { formatDateTime } from '@/i18n/format';

/** A metric name, or '__time' / '__size' for the built-in columns. */
type SortKey = string;

function StatusCell({ status }: { status: ResultTrial['status'] }) {
  const { t } = useTranslation('runs');
  if (status === 'succeeded')
    return (
      <span className="inline-flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400">
        <CheckCircle2 className="h-4 w-4" /> {t('trialStatus.succeeded')}
      </span>
    );
  if (status === 'failed')
    return (
      <span className="inline-flex items-center gap-1.5 text-red-600 dark:text-red-400">
        <XCircle className="h-4 w-4" /> {t('trialStatus.failed')}
      </span>
    );
  if (status === 'running' || status === 'queued')
    return (
      <span className="inline-flex items-center gap-1.5 text-accent-600 dark:text-accent-400">
        <Loader2 className="h-4 w-4 animate-spin" />{' '}
        {status === 'running' ? t('trialStatus.running') : t('trialStatus.queued')}
      </span>
    );
  return <span className="text-ink-500 dark:text-ink-400">{t('trialStatus.cancelled')}</span>;
}

/** Row checkbox for Blend / Stack; the wrapper's title says why it's disabled. */
function PickBox({
  id,
  label,
  checked,
  eligible,
  reason,
  max,
  onToggle,
}: {
  id: string;
  label: string;
  checked: boolean;
  eligible: boolean;
  reason: string | null;
  /** Set when the selection is full (blocks new picks, not un-picks). */
  max: number | null;
  onToggle: () => void;
}) {
  const { t } = useTranslation('runs');
  const full = !checked && max !== null;
  const title = !eligible
    ? (reason ?? undefined)
    : full
      ? t('runResults.maxMembers', { max })
      : undefined;
  return (
    <span title={title}>
      <Checkbox
        checked={checked}
        onChange={onToggle}
        disabled={!eligible || full}
        aria-label={label}
        aria-describedby={title ? `pick-why-${id}` : undefined}
      />
      {/* Disabled buttons aren't focusable; screen readers still get the reason. */}
      {title && (
        <span id={`pick-why-${id}`} className="sr-only">
          {title}
        </span>
      )}
    </span>
  );
}

const MAX_BEST_METRICS = 5;
const sortBtn = 'inline-flex items-center gap-1 hover:text-ink-900 dark:hover:text-ink-50';

export function RunResults() {
  const { t } = useTranslation('runs');
  const { runId = '' } = useParams<{ runId: string }>();
  const navigate = useNavigate();

  const run = useQuery({ queryKey: ['runs', runId], queryFn: () => runsApi.get(runId) });
  const trials = useQuery({
    queryKey: ['runs', runId, 'trials'],
    queryFn: () => runsApi.trials(runId),
    refetchInterval: (q) =>
      q.state.data?.items.some((t) => t.status === 'running' || t.status === 'queued')
        ? 4000
        : false,
  });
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

  const snap = (run.data?.snapshot ?? {}) as {
    task?: TaskType;
    sklearn_dataset?: string;
    plan_params?: Record<string, unknown> | null;
    setup_params?: {
      fh?: number;
      fold?: number;
      fold_strategy?: string;
      _time_index?: string;
    } | null;
  };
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

  const nameOf = (t: ResultTrial) =>
    t.name ?? (models.data ?? []).find((m) => m.id === t.model_id)?.name ?? t.model_id;

  const items = useMemo(() => (trials.data?.items ?? []) as ResultTrial[], [trials.data]);
  const metricKeys = useMemo(() => {
    const keys: string[] = [];
    for (const t of items)
      for (const k of Object.keys(t.metrics)) if (!keys.includes(k)) keys.push(k);
    return keys;
  }, [items]);
  const specSort = spec.data?.model_selection?.sort;
  const ranking = useMemo(
    () => resolveRanking({ keys: metricKeys, trials: items, task, specSort, planParams }),
    [metricKeys, items, task, specSort, planParams],
  );
  const primary = ranking.metric;
  const byServerRank = ranking.source === 'server-rank';

  const [sort, setSort] = useState<{ key: SortKey; desc: boolean } | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const contenders = useMemo(() => items.filter((t) => !t.is_baseline), [items]);
  const best = byServerRank
    ? (sortByServerRank(contenders).find((t) => t.status === 'succeeded' && t.rank != null) ?? null)
    : primary
      ? pickBest(contenders, primary, isLowerBetter(primary, cards))
      : null;

  const rows = useMemo(() => {
    if (!sort) {
      if (byServerRank) return sortByServerRank(items);
      if (!primary) return items;
      return sortTrials(items, primary, isLowerBetter(primary, cards));
    }
    if (sort.key === '__time' || sort.key === '__size') {
      const f = sort.key === '__time' ? 'duration_ms' : 'size_bytes';
      return items.slice().sort((a, b) => {
        const va = a[f];
        const vb = b[f];
        if (va == null || vb == null) return va == null ? (vb == null ? 0 : 1) : -1;
        return sort.desc ? vb - va : va - vb;
      });
    }
    return sortTrials(items, sort.key, isLowerBetter(sort.key, cards), sort.desc);
  }, [items, sort, primary, byServerRank, cards]);

  // Blend / Stack: which choices the server offers, and the picked members.
  const ensembleOptions = useQuery({
    queryKey: ['runs', runId, 'ensemble-options', run.data?.status],
    queryFn: () => runsApi.ensembleOptions(runId),
    enabled: !!run.data,
  });
  // Project viewers get no ensemble picking (creating one is an editor action).
  const { canEdit } = useProjectAccess(run.data?.project_id);
  const ens = canEdit && ensembleOptions.data?.supported ? ensembleOptions.data : null;
  const eligibility = useMemo(
    () => new Map((ens?.trials ?? []).map((t) => [t.id, t])),
    [ens],
  );
  const [picked, setPicked] = useState<string[]>([]);
  const [ensembleKind, setEnsembleKind] = useState<EnsembleKind | null>(null);
  // Only keep picks that are (still) eligible, in leaderboard order.
  const members = items
    .filter((t) => picked.includes(t.id) && eligibility.get(t.id)?.eligible)
    .map((t) => ({ id: t.id, name: nameOf(t) }));
  const togglePicked = (id: string) =>
    setPicked((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const [resultsTab, setResultsTab] = useState<'models' | 'deploy'>('models');
  const [pageRaw, setModelsPage] = useState(0);
  const modelsPage = clampPage(pageRaw, rows.length);

  const toggleSort = (key: SortKey) => {
    setModelsPage(0);
    setSort((s) => {
      if (s?.key === key) return { key, desc: !s.desc };
      // First click: best-first for metrics, smallest-first for time/size.
      const desc = key.startsWith('__') ? false : !isLowerBetter(key, cards);
      return { key, desc };
    });
  };

  const toggleExpanded = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  if (run.isLoading || trials.isLoading) {
    return <p className="p-6 text-sm text-ink-500 dark:text-ink-400">{t('runResults.loading')}</p>;
  }
  if (run.isError || !run.data) {
    return (
      <div className="space-y-3 p-6">
        <p className="text-sm text-red-600">{t('runResults.runError')}</p>
        <Button onClick={() => void run.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
      </div>
    );
  }

  const r = run.data;
  const failedCount = items.filter((t) => t.status === 'failed').length;
  const trainAgainPath =
    r.workspace_id && r.project_id && r.pipeline_spec_id
      ? `/workspaces/${r.workspace_id}/projects/${r.project_id}/pipeline-studio/${r.pipeline_spec_id}`
      : null;

  const sortIcon = (k: SortKey) =>
    sort?.key === k ? (
      sort.desc ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />
    ) : null;
  const ariaSort = (k: SortKey) =>
    sort?.key === k ? (sort.desc ? ('descending' as const) : ('ascending' as const)) : undefined;

  const th = 'px-3.5 py-2 text-left text-[12px] font-medium whitespace-nowrap text-ink-500 dark:text-ink-400 select-none';

  return (
    <div className="space-y-4">
      <PageHeader
        title={experiment.data?.name ?? t('runResults.title')}
        subtitle={[
          task ? t(`taskType.${task}`, { defaultValue: task }) : null,
          snap.sklearn_dataset ??
            (experiment.data?.target
              ? t('runResults.target', { target: experiment.data.target })
              : null),
          task === 'time_series' ? forecastSummary(snap.setup_params, t) : null,
          r.started_at ? t('runResults.started', { date: formatDateTime(r.started_at) }) : null,
          r.finished_at ? t('runResults.finished', { date: formatDateTime(r.finished_at) }) : null,
        ]
          .filter(Boolean)
          .join(' · ')}
        actions={
          <>
            <Button icon={FileText} onClick={() => navigate(`/runs/${runId}`)}>
              {t('runResults.runLog')}
            </Button>
            {trainAgainPath && (
              <Button variant="primary" icon={RotateCcw} onClick={() => navigate(trainAgainPath)}>
                {t('runResults.trainAgain')}
              </Button>
            )}
          </>
        }
      />

      {task === 'time_series' && snap.setup_params?._time_index === 'row_order' && (
        <p
          data-testid="no-date-notice"
          className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-600 dark:text-ink-300"
        >
          <Info className="h-3.5 w-3.5 shrink-0" aria-hidden /> {t(NO_DATE_NOTICE_KEY, { ns: 'experiments' })}
        </p>
      )}
      {trials.isError ? (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-red-600">{t('runResults.trialsError')}</p>
            <Button onClick={() => void trials.refetch()}>
              {t('actions.retry', { ns: 'common' })}
            </Button>
          </div>
        </Card>
      ) : task === 'anomaly' && items.some((t) => t.status === 'succeeded') ? (
        <AnomalyScoreCard runId={runId} trials={items} nameOf={(t) => nameOf(t as ResultTrial)} />
      ) : best ? (
        <Card className="border-accent-200 bg-gradient-to-br from-accent-50/70 to-white dark:from-accent-950/40 dark:to-ink-900">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="min-w-0">
              <div className="inline-flex items-center gap-1.5 text-[12px] font-medium text-accent-700 dark:text-accent-300">
                <Trophy className="h-4 w-4" /> {t('runResults.bestModel')}
              </div>
              <h2 className="mt-1 truncate text-lg font-semibold text-ink-900 dark:text-ink-50">
                {nameOf(best)}
              </h2>
              <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-2">
                {Object.entries(best.metrics)
                  .slice(0, MAX_BEST_METRICS)
                  .map(([k, v]) => (
                    <div key={k}>
                      <dt className="text-[11px] text-ink-500 dark:text-ink-400">{k}</dt>
                      <dd className="font-mono text-[15px] tabular-nums text-ink-900 dark:text-ink-50">
                        {formatMetric(v)}
                      </dd>
                    </div>
                  ))}
                {Object.keys(best.metrics).length > MAX_BEST_METRICS && (
                  <div>
                    <dt className="text-[11px] text-ink-500 dark:text-ink-400">{t('runResults.more')}</dt>
                    <dd className="text-[13px] text-ink-500 dark:text-ink-400">
                      {t('runResults.moreCount', {
                        count: Object.keys(best.metrics).length - MAX_BEST_METRICS,
                      })}
                    </dd>
                  </div>
                )}
                <div>
                  <dt className="text-[11px] text-ink-500 dark:text-ink-400">{t('runResults.trainingTime')}</dt>
                  <dd className="font-mono text-[15px] tabular-nums">
                    {formatDuration(best.duration_ms)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-ink-500 dark:text-ink-400">{t('runResults.modelSize')}</dt>
                  <dd className="font-mono text-[15px] tabular-nums">
                    {formatBytes(best.size_bytes)}
                  </dd>
                </div>
              </dl>
            </div>
            <div className="flex gap-2">
              <Button onClick={() => navigate(`/runs/${runId}/trials/${best.id}`)}>
                {t('runResults.viewDetails')}
              </Button>
              {best.has_artifact && (
                <Button
                  icon={Download}
                  onClick={() =>
                    void runsApi.trialDownload(runId, best.id, `${best.model_id}.pkl`)
                  }
                >
                  {t('actions.download', { ns: 'common' })}
                </Button>
              )}
            </div>
          </div>
        </Card>
      ) : (
        <Card>
          <p className="text-sm text-ink-500 dark:text-ink-400">
            {r.status === 'running' || r.status === 'queued'
              ? t('runResults.inProgress')
              : t('runResults.noneSucceeded')}
          </p>
        </Card>
      )}

      <Tabs
        tabs={[
          { value: 'models', label: t('runResults.allModels'), badge: items.length },
          { value: 'deploy', label: t('runResults.deployTab') },
        ]}
        value={resultsTab}
        onChange={setResultsTab}
        aria-label={t('runResults.sectionsAria')}
      >
        {resultsTab === 'models' ? (
          <div className="space-y-3">
        {ens && ens.trials.filter((t) => t.eligible).length >= ens.min_members ? (
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
            {t('runResults.pickHint', { min: ens.min_members, max: ens.max_members })}
          </p>
        ) : r.status === 'succeeded' && ensembleOptions.data?.reason ? (
          <p className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-500 dark:text-ink-400">
            <Info className="h-3.5 w-3.5 shrink-0" aria-hidden /> {ensembleOptions.data.reason}
          </p>
        ) : null}
        <Card
          header={
            <>
              <span>{t('runResults.allModels')}</span>
              <span className="text-[12px] font-normal text-ink-500 dark:text-ink-400">
                {failedCount
                  ? t('runResults.trainedFailed', { count: items.length, failed: failedCount })
                  : t('runResults.trained', { count: items.length })}
                {primary
                  ? ` · ${t('runResults.rankedBy', { metric: primary })}`
                  : byServerRank
                    ? ` · ${t('runResults.rankedByEngine')}`
                    : ''}
              </span>
            </>
          }
          className="overflow-hidden"
        >
          <div className="-mx-3.5 -my-3 overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr>
                  <th className={th} />
                  <th className={th}>{t('runResults.model')}</th>
                  {metricKeys.map((k) => (
                    <th key={k} className={`${th} text-right`} aria-sort={ariaSort(k)}>
                      <button type="button" onClick={() => toggleSort(k)} className={sortBtn}>
                        {k} {sortIcon(k)}
                      </button>
                    </th>
                  ))}
                  <th className={`${th} text-right`} aria-sort={ariaSort('__time')}>
                    <button type="button" onClick={() => toggleSort('__time')} className={sortBtn}>
                      {t('runResults.trainingTime')} {sortIcon('__time')}
                    </button>
                  </th>
                  <th className={`${th} text-right`} aria-sort={ariaSort('__size')}>
                    <button type="button" onClick={() => toggleSort('__size')} className={sortBtn}>
                      {t('runResults.size')} {sortIcon('__size')}
                    </button>
                  </th>
                  <th className={th}>{t('fields.status', { ns: 'common' })}</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr>
                    <td
                      colSpan={metricKeys.length + 5}
                      className="px-3.5 py-6 text-center text-sm text-ink-500 dark:text-ink-400"
                    >
                      {t('runResults.noModels')}
                    </td>
                  </tr>
                )}
                {paginate(rows, modelsPage).map((trial) => {
                  const failed = trial.status === 'failed';
                  const open = expanded.has(trial.id);
                  return (
                    <Fragment key={trial.id}>
                      <tr className="border-t border-[#f1f1f3] dark:border-ink-800">
                        <td className="w-8 whitespace-nowrap pl-3.5">
                          <span className="inline-flex items-center gap-2 align-middle">
                          {ens && (
                            <PickBox
                              id={trial.id}
                              label={t('runResults.pickAria', { model: nameOf(trial) })}
                              checked={members.some((m) => m.id === trial.id)}
                              eligible={!!eligibility.get(trial.id)?.eligible}
                              reason={eligibility.get(trial.id)?.reason ?? null}
                              max={members.length >= ens.max_members ? ens.max_members : null}
                              onToggle={() => togglePicked(trial.id)}
                            />
                          )}
                          {failed && (
                            <button
                              type="button"
                              aria-label={open ? t('runResults.hideError') : t('runResults.showError')}
                              aria-expanded={open}
                              onClick={() => toggleExpanded(trial.id)}
                              className="text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50"
                            >
                              {open ? (
                                <ChevronDown className="h-4 w-4" />
                              ) : (
                                <ChevronRight className="h-4 w-4" />
                              )}
                            </button>
                          )}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-3.5 py-2 font-medium text-ink-900 dark:text-ink-50">
                          {failed ? (
                            nameOf(trial)
                          ) : (
                            <Link
                              className="hover:text-accent-600"
                              to={`/runs/${runId}/trials/${trial.id}`}
                            >
                              {nameOf(trial)}
                            </Link>
                          )}
                          {best?.id === trial.id && (
                            <Trophy
                              role="img"
                              className="ml-1.5 inline h-3.5 w-3.5 text-accent-600"
                              aria-label={t('runResults.bestModel')}
                            />
                          )}
                        </td>
                        {metricKeys.map((k) => (
                          <td key={k} className="px-3.5 py-2 text-right font-mono tabular-nums">
                            {formatMetric(trial.metrics[k])}
                          </td>
                        ))}
                        <td className="whitespace-nowrap px-3.5 py-2 text-right font-mono tabular-nums">
                          {formatDuration(trial.duration_ms)}
                        </td>
                        <td className="whitespace-nowrap px-3.5 py-2 text-right font-mono tabular-nums">
                          {formatBytes(trial.size_bytes)}
                        </td>
                        <td className="whitespace-nowrap px-3.5 py-2">
                          <StatusCell status={trial.status} />
                        </td>
                      </tr>
                      {failed && open && (
                        <tr className="bg-red-50/60 dark:bg-red-950/20">
                          <td />
                          <td colSpan={metricKeys.length + 4} className="px-3.5 py-2.5">
                            <p className="mb-1 text-[12px] font-medium text-red-700 dark:text-red-300">
                              {t('runResults.whyFailed')}
                            </p>
                            <pre className="whitespace-pre-wrap break-words font-mono text-[12px] text-ink-800 dark:text-ink-100">
                              {trial.error ?? t('runResults.noErrorMessage')}
                            </pre>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
        <Pagination page={modelsPage} total={rows.length} onPage={setModelsPage} />
        {ens && members.length >= ens.min_members && (
          <EnsembleActionBar
            count={members.length}
            onBlend={() => setEnsembleKind('blend')}
            onStack={() => setEnsembleKind('stack')}
            onClear={() => setPicked([])}
          />
        )}
        {ens && ensembleKind && (
          <EnsembleDialog
            key={`${ensembleKind}:${members.map((m) => m.id).join(',')}`}
            open
            kind={ensembleKind}
            runId={runId}
            options={ens}
            members={members}
            onClose={() => setEnsembleKind(null)}
            onCreated={() => {
              setEnsembleKind(null);
              setPicked([]);
            }}
          />
        )}
          </div>
        ) : (
          <DeployExportPanel
            runId={runId}
            workspaceId={r.workspace_id}
            trials={items}
            defaultTrialId={best?.id}
          />
        )}
      </Tabs>
    </div>
  );
}

/** "Horizon 12 · 3 expanding folds" from the run's recorded setup params. */
function forecastSummary(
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
