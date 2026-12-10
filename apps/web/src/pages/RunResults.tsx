/**
 * The run's Leaderboard tab (`/runs/:runId`, the default tab once a run is
 * done): best-model highlight, sortable leaderboard (metrics, training time,
 * model size), failed-trial errors and Blend / Stack / Compare picks.
 * Its data comes from `useRunResults()`, shared with the run header.
 */

import { LeaderboardInsights } from '@/components/automl/LeaderboardInsights';
import { Fragment, useCallback, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { FailureNote } from '@/components/FailureNote';
import { TrialWarnings } from '@/components/preflight/TrialWarnings';
import { ensembleReasonText } from '@/components/ensembles/ensembleText';
import { useTranslation } from 'react-i18next';
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  ChevronDown,
  BarChart3,
  ChevronRight,
  Download,
  Info,
  Loader2,
  Trophy,
  XCircle,
} from 'lucide-react';
import { runsApi } from '@/api/endpoints';
import { localizeCode } from '@/api/errors';
import type { EnsembleKind } from '@/api/types';
import { modelsZipFilename, modelsZipPath } from '@/api/downloads';
import { ImpactLine } from '@/components/impact/ImpactLine';
import { AnomalyScoreCard } from '@/components/AnomalyScoreCard';
import { ModelDownloadButton } from '@/components/ModelDownload';
import { ModelReportButton } from '@/components/ModelReportButton';
import { ShareButton } from '@/components/ShareButton';
import { useNoFileReason, type DownloadableModel } from '@/hooks/useModelDownload';
import { displayExperimentName } from '@/nav/routes';
import { useDownloadRunning, useDownloads } from '@/state/downloads';
import { NO_DATE_NOTICE_KEY } from '@/components/ForecastSettings.helpers';
import { CombineDialog, EnsembleActionBar, EnsembleDialog } from '@/components/ensembles/EnsembleActions';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { MetricHelp } from '@/components/MetricHelp';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Checkbox } from '@/components/ui/Checkbox';
import {
  formatBytes,
  formatDuration,
  formatMetric,
  isLowerBetter,
  sortTrials,
  type ResultTrial,
  metricSlug,
  PR_AUC,
} from './runResults.helpers';
import type { RunResultsData } from './useRunResults';
import { Pagination } from '@/components/ui/Pagination';
import { RunStateNotice } from '@/components/RunStateNotice';
import { useRunLinks } from '@/nav/runLinks';
import { pageParam, useUrlState } from '@/nav/useUrlState';
import { clampPage, paginate } from '@/components/ui/paginate';
import { TrialQuickCharts } from '@/components/charts/TrialQuickCharts';
import { RecipeChip } from '@/components/RecipeChip';
import { useRecipeLabel } from '@/components/useRecipeLabel';
import { runIsLeakFree, runUsesRecipes, trialRecipeKey } from '@/components/recipes.helpers';
import { Select } from '@/components/ui/Select';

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

/** Row checkbox (download, compare, Blend / Stack); the wrapper's title says why it's disabled. */
function PickBox({
  id,
  label,
  checked,
  eligible,
  reason,
  onToggle,
}: {
  id: string;
  label: string;
  checked: boolean;
  eligible: boolean;
  reason: string | null;
  onToggle: () => void;
}) {
  const title = eligible ? undefined : (reason ?? undefined);
  return (
    <span title={title}>
      <Checkbox
        checked={checked}
        onChange={onToggle}
        disabled={!eligible}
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

/** `?sort=AUC` (ascending) or `?sort=-AUC`. */
function parseSort(raw: string | null): { key: SortKey; desc: boolean } | null {
  if (!raw || raw === '-') return null;
  return raw.startsWith('-') ? { key: raw.slice(1), desc: true } : { key: raw, desc: false };
}

/** Characters of a model id kept in `?pick=` (unique within a run; keeps the URL short). */
const PICK_CHARS = 8;

const MAX_BEST_METRICS = 5;
const sortBtn = 'inline-flex items-center gap-1 hover:text-ink-900 dark:hover:text-ink-50';

export function RunLeaderboard({
  data,
  onCompare,
  previousRunId,
}: {
  data: RunResultsData;
  /** Last run with results, offered when this one has none. */
  previousRunId?: string | null;
  /** Opens the Compare tab for two picked models. */
  onCompare?: (a: string, b: string) => void;
}) {
  const { t } = useTranslation('runs');
  const navigate = useNavigate();
  const links = useRunLinks();
  const { runId, run, trials, experiment, snap, task, cards, nameOf, items, metricKeys, primary, engineMetric, byServerRank, unranked, best, ranked } =
    data;
  // Engine metric names ("Prec.", "TT (Sec)") in the interface language; unknown ones show as sent.
  const metricName = (k: string) =>
    (t as unknown as (key: string, o: { defaultValue: string }) => string)(
      `metricNames.${metricSlug(k)}`,
      { defaultValue: k },
    );

  // Sort, page and picks live in the URL: leaving and coming back keeps them.
  const { params, patch, page: pageRaw, setPage: setModelsPage } = useUrlState();
  const sortParam = params.get('sort');
  const sort = useMemo(() => parseSort(sortParam), [sortParam]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  // Below 2xl only the first metrics show; the rest wait behind a toggle so nothing hides under the sticky Download column.
  const [allColumns, setAllColumns] = useState(false);
  const [chartsOpen, setChartsOpen] = useState<Set<string>>(new Set());

  const sortedRows = useMemo(() => {
    if (!sort) return ranked;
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
  }, [items, sort, ranked, cards]);

  // Recipes: a chip per row and a filter, only when models trained with more than the base.
  const recipeLabel = useRecipeLabel();
  const usesRecipes = runUsesRecipes(items);
  const leakFree = runIsLeakFree(items);
  const recipeFilter = params.get('rcp');
  const recipeOptions = useMemo(() => {
    const seen = new Map<string, string>();
    for (const x of items) if (!x.is_baseline && !seen.has(trialRecipeKey(x))) seen.set(trialRecipeKey(x), recipeLabel(x.recipe));
    return [...seen].map(([value, label]) => ({ value, label }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items]);
  const rows = useMemo(
    () =>
      usesRecipes && recipeFilter
        ? sortedRows.filter((x) => trialRecipeKey(x) === recipeFilter)
        : sortedRows,
    [sortedRows, usesRecipes, recipeFilter],
  );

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
  const pickParam = params.get('pick') ?? '';
  const picked = useMemo(() => {
    const short = new Set(pickParam.split(',').filter(Boolean));
    return items.filter((x) => short.has(x.id.slice(0, PICK_CHARS))).map((x) => x.id);
  }, [pickParam, items]);
  const setPicked = useCallback(
    (ids: string[]) => patch({ pick: ids.map((id) => id.slice(0, PICK_CHARS)).join(',') }),
    [patch],
  );
  const [ensembleKind, setEnsembleKind] = useState<EnsembleKind | null>(null);
  const [combineOpen, setCombineOpen] = useState(false);
  // Models that can be combined, in leaderboard order.
  const members = items
    .filter((t) => picked.includes(t.id) && eligibility.get(t.id)?.eligible)
    .map((t) => ({ id: t.id, name: nameOf(t) }));
  // Anyone may pick models to download; editors also to combine.
  const chosen = items.filter(
    (t) => picked.includes(t.id) && (t.has_artifact || eligibility.get(t.id)?.eligible),
  );
  const noFileReason = useNoFileReason();
  const startDownload = useDownloads((s) => s.start);
  const asDownload = (trial: ResultTrial): DownloadableModel => ({
    runId,
    trialId: trial.id,
    modelId: trial.model_id,
    name: nameOf(trial),
    isBaseline: trial.is_baseline,
    status: trial.status,
    hasArtifact: trial.has_artifact,
    sizeBytes: trial.size_bytes,
  });
  const withFile = items.filter((x) => x.has_artifact);
  const zipName = experiment.data ? displayExperimentName(experiment.data.name) : null;
  const downloadZip = (rowsToGet: ResultTrial[] | null) => {
    const list = rowsToGet ?? withFile;
    void startDownload({
      key: `${runId}:zip:${rowsToGet ? list.map((x) => x.id).join(',') : 'all'}`,
      label: rowsToGet
        ? t('downloads.selectedLabel', { count: list.length, n: list.length })
        : t('downloads.allLabel', { count: list.length, n: list.length }),
      path: modelsZipPath(runId, rowsToGet ? list.map((x) => x.id) : undefined),
      filename: modelsZipFilename(zipName, runId),
      expectedBytes: list.reduce((sum, x) => sum + (x.size_bytes ?? 0), 0) || null,
    });
  };
  const downloadingAll = useDownloadRunning(`${runId}:zip:all`);
  const chosenFiles = chosen.filter((x) => x.has_artifact);
  const downloadingChosen = useDownloadRunning(`${runId}:zip:${chosenFiles.map((x) => x.id).join(',')}`);
  const togglePicked = (id: string) =>
    setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);

  const modelsPage = clampPage(pageRaw, rows.length);

  const toggleSort = (key: SortKey) => {
    // First click: best-first for metrics, smallest-first for time/size.
    const desc =
      sort?.key === key ? !sort.desc : key.startsWith('__') ? false : !isLowerBetter(key, cards);
    patch({ sort: `${desc ? '-' : ''}${key}`, page: pageParam(0) });
  };

  const toggleExpanded = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  if (!run.data) return null;
  if (trials.isLoading) {
    return <p className="py-6 text-sm text-ink-500 dark:text-ink-400">{t('runResults.loading')}</p>;
  }

  const r = run.data;
  const failedCount = items.filter((t) => t.status === 'failed').length;
  // When nothing trained: the distinct reasons (most common first), in the interface language.
  const failedGroups = (() => {
    const groups = new Map<string, number>();
    for (const x of items) {
      if (x.status !== 'failed') continue;
      const text = localizeCode(x.error_code, x.error_params, x.error) ?? t('runResults.noErrorMessage');
      groups.set(text, (groups.get(text) ?? 0) + 1);
    }
    return [...groups].map(([text, count]) => ({ text, count })).sort((p, q) => q.count - p.count).slice(0, 3);
  })();
  // Two picked models open the Compare tab (Blend / Stack need the same picks).
  const comparePair =
    onCompare && chosen.length === 2 && chosen.every((x) => x.status === 'succeeded')
      ? ([chosen[0]!.id, chosen[1]!.id] as const)
      : null;
  const combineBlocked = !ens
    ? null
    : members.length < chosen.length
      ? t('runResults.notCombinable')
      : members.length < ens.min_members
        ? t('runResults.minMembers', { min: ens.min_members })
        : members.length > ens.max_members
          ? t('runResults.maxMembers', { max: ens.max_members })
          : null;

  const sortIcon = (k: SortKey) =>
    sort?.key === k ? (
      sort.desc ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />
    ) : null;
  const ariaSort = (k: SortKey) =>
    sort?.key === k ? (sort.desc ? ('descending' as const) : ('ascending' as const)) : undefined;

  const extraCol = allColumns ? '' : 'hidden 2xl:table-cell';
  const th = 'px-3.5 py-2 text-left text-[12px] font-medium whitespace-nowrap text-ink-500 dark:text-ink-400 select-none';

  return (
    <div className="space-y-4">
      <RunStateNotice run={r} previousRunId={previousRunId} />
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
      ) : best && !unranked ? (
        <Card className="border-accent-200 bg-gradient-to-br from-accent-50/70 to-white dark:from-accent-950/40 dark:to-ink-900">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="min-w-0">
              <div className="inline-flex items-center gap-1.5 text-[12px] font-medium text-accent-700 dark:text-accent-300">
                <Trophy className="h-4 w-4" /> {t('runResults.bestModel')}
                <HelpTip id="runs.bestModel" />
              </div>
              <h2 className="mt-1 truncate text-lg font-semibold text-ink-900 dark:text-ink-50">
                {nameOf(best, usesRecipes)}
                {usesRecipes && <RecipeChip recipe={best.recipe} />}
              </h2>
              <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-2">
                {Object.entries(best.metrics)
                  .slice(0, MAX_BEST_METRICS)
                  .map(([k, v]) => (
                    <div key={k}>
                      <dt className="inline-flex items-center gap-1 text-[11px] text-ink-500 dark:text-ink-400">
                        {metricName(k)}
                        <MetricHelp metric={k} />
                      </dt>
                      <dd className="font-mono text-[15px] tabular-nums text-ink-900 dark:text-ink-50">
                        {formatMetric(v)}
                      </dd>
                    </div>
                  ))}
                {Object.keys(best.metrics).length > MAX_BEST_METRICS && (
                  <div>
                    <dt className="text-[11px] text-ink-500 dark:text-ink-400">{t('runResults.more')}</dt>
                    <dd className="font-mono text-[15px] tabular-nums text-ink-500 dark:text-ink-400">
                      +{Object.keys(best.metrics).length - MAX_BEST_METRICS}
                    </dd>
                  </div>
                )}
                <div>
                  <dt className="inline-flex items-center gap-1 text-[11px] text-ink-500 dark:text-ink-400">
                    {t('runResults.trainingTime')}
                    <HelpTip id="runs.trainingTime" />
                  </dt>
                  <dd className="font-mono text-[15px] tabular-nums">
                    {formatDuration(best.duration_ms)}
                  </dd>
                </div>
                <div>
                  <dt className="inline-flex items-center gap-1 text-[11px] text-ink-500 dark:text-ink-400">
                    {t('runResults.modelSize')}
                    <HelpTip id="runs.modelSize" />
                  </dt>
                  <dd className="font-mono text-[15px] tabular-nums">
                    {formatBytes(best.size_bytes)}
                  </dd>
                </div>
              </dl>
              <ImpactLine
                runId={runId}
                trialId={best.id}
                task={task}
                projectId={r.project_id}
                pipelineId={r.pipeline_spec_id}
                experimentId={r.experiment_id}
              />
            </div>
            <div className="flex gap-2">
              <Button onClick={() => navigate(links.model(runId, best.id))}>
                {t('runResults.viewDetails')}
              </Button>
              <ModelDownloadButton model={asDownload(best)} />
              <ModelReportButton model={asDownload(best)} />
              {canEdit && <ShareButton runId={runId} />}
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
          {failedGroups.length > 0 && r.status !== 'running' && r.status !== 'queued' && (
            <div className="mt-3 space-y-2">
              <p className="text-[12px] font-medium text-ink-700 dark:text-ink-200">{t('runResults.allFailedWhy')}</p>
              <ul className="space-y-1 text-[12.5px] text-ink-700 dark:text-ink-200">
                {failedGroups.map((g) => (
                  <li key={g.text}>
                    {g.text}{' '}
                    <span className="text-ink-500 dark:text-ink-400">({t('runResults.failedGroup', { count: g.count })})</span>
                  </li>
                ))}
              </ul>
              {data.trainAgainPath && (
                <Link className="btn-secondary inline-flex text-xs" to={data.trainAgainPath}>
                  {t('runResults.editPipeline')}
                </Link>
              )}
            </div>
          )}
        </Card>
      )}

      <div className="space-y-3">
        {ens && ens.trials.filter((t) => t.eligible).length >= ens.min_members ? (
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
            {t('runResults.pickHint', { min: ens.min_members, max: ens.max_members })} <HelpTip id="runs.pickModels" />
          </p>
        ) : r.status === 'succeeded' && ensembleOptions.data?.reason ? (
          <p className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-500 dark:text-ink-400">
            <Info className="h-3.5 w-3.5 shrink-0" aria-hidden />{' '}
            {ensembleReasonText(
              t,
              ensembleOptions.data.reason_code,
              ensembleOptions.data.reason_params,
              ensembleOptions.data.reason,
            )}
          </p>
        ) : null}
        {(primary ?? engineMetric) === PR_AUC ? (
          <p className="inline-flex items-start gap-1.5 text-[12.5px] text-ink-500 dark:text-ink-400">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
            <span>{t('runResults.rankedByPrAuc')}</span>
            <HelpTip id="terms.pr_auc" />
          </p>
        ) : null}
        {unranked && items.length > 0 ? (
          <p className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-500 dark:text-ink-400">
            <Info className="h-3.5 w-3.5 shrink-0" aria-hidden /> {t('runResults.unrankedNote')}
          </p>
        ) : null}
        <Card
          header={
            <>
              <span className="inline-flex items-center gap-1.5">
                {t('runResults.allModels')}
                <HelpTip id="runs.leaderboard" />
              </span>
              <span className="text-[12px] font-normal text-ink-500 dark:text-ink-400">
                {failedCount
                  ? t('runResults.trainedFailed', { count: items.length, failed: failedCount })
                  : t('runResults.trained', { count: items.length })}
                {primary
                  ? ` · ${t('runResults.rankedBy', { metric: primary })}`
                  : byServerRank
                    ? engineMetric
                      ? ` · ${t('runResults.rankedBy', { metric: metricName(engineMetric) })}`
                      : unranked
                        ? ''
                        : ` · ${t('runResults.rankedByEngine')}`
                    : ''}
              </span>
              {items.length > 0 && (
                <span
                  className="ml-auto"
                  title={withFile.length === 0 ? t('downloads.noneWithFile') : undefined}
                >
                  <Button
                    icon={Download}
                    disabled={withFile.length === 0 || downloadingAll}
                    onClick={() => downloadZip(null)}
                  >
                    {downloadingAll ? t('downloads.downloading') : t('downloads.all', { n: withFile.length })}
                  </Button>
                </span>
              )}
            </>
          }
          className="overflow-hidden"
        >
          {(usesRecipes || leakFree || metricKeys.length > 3) && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-0.5 pb-3">
              {usesRecipes && (
                <div className="flex items-center gap-2 text-[12.5px] text-ink-700 dark:text-ink-200">
                  <label htmlFor="recipe-filter" className="font-medium">
                    {t('recipes.filterLabel')}
                  </label>
                  <Select
                    id="recipe-filter"
                    className="w-48"
                    value={recipeFilter ?? ''}
                    options={[{ value: '', label: t('recipes.filterAll') }, ...recipeOptions]}
                    onChange={(v) => patch({ rcp: v, page: pageParam(0) })}
                  />
                </div>
              )}
              {metricKeys.length > 3 && (
                <button
                  type="button"
                  aria-pressed={allColumns}
                  onClick={() => setAllColumns((v) => !v)}
                  className="btn-ghost text-[12.5px] 2xl:hidden"
                >
                  {allColumns ? t('runResults.fewerColumns') : t('runResults.moreColumns')}
                </button>
              )}
              {leakFree && (
                <p
                  data-testid="leak-free-note"
                  className="inline-flex items-center gap-1.5 text-[12.5px] text-ink-600 dark:text-ink-300"
                >
                  {t('recipes.leakFree')}
                  <HelpTip id="runs.leakFree" />
                </p>
              )}
            </div>
          )}
          {/* Scrolls sideways on its own; the model's downloads stay in view. */}
          <div
            role="region"
            aria-label={t('runResults.tableAria')}
            tabIndex={0}
            className="-mx-3.5 -my-3 overflow-x-auto [scrollbar-width:thin] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-500"
          >
            <table className="w-full text-sm">
              <thead>
                <tr>
                  <th className={th} />
                  <th className={th}>{t('runResults.model')}</th>
                  {metricKeys.map((k, i) => (
                    <th key={k} className={`${th} text-right ${i > 2 ? extraCol : ''}`} aria-sort={ariaSort(k)}>
                      <span className="inline-flex items-center gap-1">
                        <button type="button" onClick={() => toggleSort(k)} className={sortBtn}>
                          {metricName(k)} {sortIcon(k)}
                        </button>
                        <MetricHelp metric={k} />
                      </span>
                    </th>
                  ))}
                  <th className={`${th} text-right ${extraCol}`} aria-sort={ariaSort('__time')}>
                    <span className="inline-flex items-center gap-1">
                      <button type="button" onClick={() => toggleSort('__time')} className={sortBtn}>
                        {t('runResults.trainingTime')} {sortIcon('__time')}
                      </button>
                      <HelpTip id="runs.trainingTime" />
                    </span>
                  </th>
                  <th className={`${th} text-right ${extraCol}`} aria-sort={ariaSort('__size')}>
                    <span className="inline-flex items-center gap-1">
                      <button type="button" onClick={() => toggleSort('__size')} className={sortBtn}>
                        {t('runResults.size')} {sortIcon('__size')}
                      </button>
                      <HelpTip id="runs.modelSize" />
                    </span>
                  </th>
                  <th className={`${th} ${extraCol}`}>
                    <WithHelp id="runs.trialStatus">{t('fields.status', { ns: 'common' })}</WithHelp>
                  </th>
                  <th
                    className={`${th} sticky right-0 z-10 bg-white text-right shadow-[inset_1px_0_0_#ececef] dark:bg-ink-900 dark:shadow-[inset_1px_0_0_#27272a]`}
                  >
                    {t('actions.download', { ns: 'common' })}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr>
                    <td
                      colSpan={metricKeys.length + 6}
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
                          {(ens || withFile.length > 0) && (
                            <PickBox
                              id={trial.id}
                              label={t('runResults.pickAria', { model: nameOf(trial) })}
                              checked={chosen.some((m) => m.id === trial.id)}
                              eligible={trial.has_artifact || !!eligibility.get(trial.id)?.eligible}
                              reason={(() => {
                                const row = eligibility.get(trial.id);
                                return row?.reason
                                  ? ensembleReasonText(t, row.reason_code, row.reason_params, row.reason)
                                  : noFileReason(asDownload(trial));
                              })()}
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
                            nameOf(trial, usesRecipes)
                          ) : (
                            <Link
                              className="hover:text-accent-600"
                              to={links.model(runId, trial.id)}
                            >
                              {nameOf(trial, usesRecipes)}
                            </Link>
                          )}
                          {usesRecipes && !trial.is_baseline && <RecipeChip recipe={trial.recipe} />}
                          {best?.id === trial.id && !unranked && (
                            <Trophy
                              role="img"
                              className="ml-1.5 inline h-3.5 w-3.5 text-accent-600"
                              aria-label={t('runResults.bestModel')}
                            />
                          )}
                          <TrialWarnings notes={trial.notes} model={nameOf(trial)} />
                        </td>
                        {metricKeys.map((k, i) => (
                          <td
                            key={k}
                            className={`px-3.5 py-2 text-right font-mono tabular-nums ${i > 2 ? extraCol : ''}`}
                          >
                            {formatMetric(trial.metrics[k])}
                          </td>
                        ))}
                        <td className={`whitespace-nowrap px-3.5 py-2 text-right font-mono tabular-nums ${extraCol}`}>
                          {formatDuration(trial.duration_ms)}
                        </td>
                        <td className={`whitespace-nowrap px-3.5 py-2 text-right font-mono tabular-nums ${extraCol}`}>
                          {formatBytes(trial.size_bytes)}
                        </td>
                        <td className={`whitespace-nowrap px-3.5 py-2 ${extraCol}`}>
                          <StatusCell status={trial.status} />
                        </td>
                        {/* Borders as inset shadows: a collapsed-table border does not travel with a sticky cell. */}
                        <td className="sticky right-0 z-10 whitespace-nowrap bg-white px-3.5 py-1.5 text-right shadow-[inset_1px_0_0_#ececef,inset_0_1px_0_#f1f1f3,-8px_0_8px_-8px_rgba(9,9,11,0.12)] dark:bg-ink-900 dark:shadow-[inset_1px_0_0_#27272a,inset_0_1px_0_#27272a,-8px_0_8px_-8px_rgba(0,0,0,0.5)]">
                          <span className="inline-flex items-center gap-1">
                            {trial.status === 'succeeded' && trial.has_artifact && (
                              <button
                                type="button"
                                aria-expanded={chartsOpen.has(trial.id)}
                                aria-label={t('charts.rowToggle', { model: nameOf(trial) })}
                                title={t('charts.rowToggle', { model: nameOf(trial) })}
                                onClick={() =>
                                  setChartsOpen((prev) => {
                                    const next = new Set(prev);
                                    if (!next.delete(trial.id)) next.add(trial.id);
                                    return next;
                                  })
                                }
                                className="rounded p-1 text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50"
                              >
                                <BarChart3 className="h-4 w-4" />
                              </button>
                            )}
                            <ModelDownloadButton compact iconOnly={links.embedded} model={asDownload(trial)} />
                          </span>
                        </td>
                      </tr>
                      {!failed && chartsOpen.has(trial.id) && (
                        <tr className="bg-ink-50/60 dark:bg-ink-800/30">
                          <td colSpan={metricKeys.length + 6} className="px-3.5 py-3">
                            <TrialQuickCharts
                              runId={runId}
                              trialId={trial.id}
                              task={task}
                              name={nameOf(trial)}
                              href={links.model(runId, trial.id)}
                            />
                          </td>
                        </tr>
                      )}
                      {failed && open && (
                        <tr className="bg-red-50/60 dark:bg-red-950/20">
                          <td />
                          <td colSpan={metricKeys.length + 5} className="px-3.5 py-2.5">
                            <p className="mb-1 text-[12px] font-medium text-red-700 dark:text-red-300">
                              {t('runResults.whyFailed')}
                            </p>
                            <FailureNote
                              className="text-[12.5px] text-ink-800 dark:text-ink-100"
                              error={trial.error}
                              code={trial.error_code}
                              params={trial.error_params}
                              fallback={t('runResults.noErrorMessage')}
                            />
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
        {chosen.length > 0 && (
          <EnsembleActionBar
            count={chosen.length}
            onCombine={ens ? () => setCombineOpen(true) : undefined}
            combineBlocked={combineBlocked}
            onClear={() => setPicked([])}
            onCompare={comparePair ? () => onCompare?.(comparePair[0], comparePair[1]) : undefined}
            onDownload={chosenFiles.length > 0 ? () => downloadZip(chosenFiles) : undefined}
            downloading={downloadingChosen}
          />
        )}
        {ens && (
          <CombineDialog
            open={combineOpen}
            onClose={() => setCombineOpen(false)}
            onChoose={(kind) => {
              setCombineOpen(false);
              setEnsembleKind(kind);
            }}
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
      <LeaderboardInsights
        runId={runId}
        enabled={
          (task === 'classification' || task === 'regression' || task === 'time_series') &&
          items.filter((x) => x.status === 'succeeded' && !x.is_baseline).length >= 2
        }
      />
    </div>
  );
}
