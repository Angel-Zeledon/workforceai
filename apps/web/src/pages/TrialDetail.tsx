/**
 * Trial Detail — `/runs/:runId/trials/:trialId`.
 *
 * One candidate model from a `compare_models` / `search` run, presented as
 * a self-contained model dashboard:
 *
 *   [breadcrumb] · h1 · pill (Rank · Best · Promoted) · [Download · Promote]
 *   [KPI strip — every numeric metric, primary metric ★, Δ vs best]
 *   [Tabs: Overview | Pipeline | Hyperparameters | Plots | Artifact]
 *
 * - Overview: sklearn's native nested-box pipeline diagram (the same
 *   one Jupyter shows with `set_config(display='diagram')`) + run
 *   context block (dataset, target, fold, train_size, session_id) +
 *   "vs Best" deltas if this isn't the winning trial.
 * - Pipeline: explicit vertical step-flow with class + module +
 *   per-step params accordion. Complementary to Overview's diagram.
 * - Hyperparameters: sortable table of the *final estimator* params.
 * - Plots: model diagnostics, sub-grouped by category (Diagnostics /
 *   Explainability / Curves / Raw) — every plot generated on-demand
 *   from the trial pickle. No promote required.
 * - Artifact: file metadata + sha256 + on-disk path.
 *
 * Download (`ModelDownloadButton`) is fetched with the bearer token and goes
 * on in the shell's tray; a plain `<a download>` skips
 * headers and 401s.
 */

import {
  ArrowRight,
  Check,
  FileText,
  GitCompare,
  Rocket,
  ScrollText,
  Sparkles,
  Star,
  Trash2,
  Undo2,
} from 'lucide-react';
import { useEffect, useId, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import type { TFunction } from 'i18next';
import { Trans, useTranslation } from 'react-i18next';
import { LazyPlot as Plot } from '@/components/LazyPlot';
import {
  describeApi,
  pipelinesApi,
  plotsApi,
  runsApi,
  trialsApi,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { trialNotes } from '@/api/errors';
import { Dialog } from '@/components/Dialog';
import {
  CalibrateDialog,
  EnsembleDialog,
  TuneDialog,
} from '@/components/TrialActionDialog';
import { DeployExportPanel } from '@/components/deploy/DeployExportPanel';
import { GainsSummary } from '@/components/gains/GainsSummary';
import { ModelDownloadButton } from '@/components/ModelDownload';
import { ModelReportButton } from '@/components/ModelReportButton';
import { DeployFromPipelineDialog } from '@/components/DeployFromPipelineDialog';
import { EventLogDrawer } from '@/components/EventLogDrawer';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { PipelineDiagram } from '@/components/PipelineDiagram';
import { plainStepName } from '@/components/pipelineNames';
import type { PipelineNode, PlotEnvelope, SeriesResults, TaskType } from '@/api/types';
import { ForecastBacktestPanel } from '@/components/automl/ForecastBacktestPanel';
import { TrialTools } from '@/components/automl/TrialTools';
import { SeriesResultsSection } from '@/components/SeriesResultsSection';
import { PageHeader } from '@/components/ui/PageHeader';
import { Button } from '@/components/ui/Button';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { Tabs } from '@/components/ui/Tabs';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { MetricHelp } from '@/components/MetricHelp';
import type { MenuEntry } from '@/components/ui/OverflowMenu';
import { openInPipelineHref, useRunLinks } from '@/nav/runLinks';
import { useUrlTab } from '@/nav/useUrlTab';
import { BacktestPanel } from '@/components/backtest/BacktestPanel';
import { ModelCardPanel } from './ModelCard';
import { RecipeApplied } from '@/components/RecipeApplied';
import { PLOT_COLORS, usePlotlyTheme } from '@/hooks/usePlotlyTheme';
import { FairnessDecisionPanel } from '@/components/fairness/FairnessDecisionPanel';
import { MitigationPanel } from '@/components/fairness/MitigationPanel';
import { FairnessPanel } from '@/components/fairness/FairnessPanel';
import { FairnessSummaryCard } from '@/components/fairness/FairnessSummaryCard';
import { AgentArtifactsCard } from '@/components/agents/AgentArtifactsCard';
import { TrialExplainCard } from '@/components/explain/TrialExplainCard';
import { UpliftPanel } from '@/components/uplift/UpliftPanel';
import { WhatIfPanel } from '@/components/whatif/WhatIfPanel';
import { ResponsibleAIPanel } from '@/components/rai/ResponsibleAIPanel';
import { ImpactPanel } from '@/components/impact/ImpactPanel';
import { ChartTextAlternative } from '@/components/ChartTextAlternative';
import { ModelKeyCharts } from '@/components/charts/ModelKeyCharts';
import {
  EMPTY_VALUE,
  formatBytes,
  formatDateTime,
  formatFixed,
  formatInteger,
  formatNumber,
} from '@/i18n/format';
import { plotTitleKey } from './plotTitles';
import {
  ensembleMetricKey,
  formatMetric as formatMetricValue,
  formatMetricCompact,
  isLowerBetter,
  metricSlug,
  type ResultTrial,
} from './runResults.helpers';
import { ValidationReportPanel } from '@/components/valreport/ValidationReportPanel';

const ASCENDING_METRICS = new Set(['MAE', 'MSE', 'RMSE', 'RMSLE', 'MAPE', 'TT (Sec)']);

type Tab =
  | 'overview'
  | 'pipeline'
  | 'params'
  | 'plots'
  | 'predict'
  | 'whatif'
  | 'rai'
  | 'validation'
  | 'modelCard'
  | 'impact'
  | 'fairness'
  | 'uplift'
  | 'backtest'
  | 'artifact'
  | 'deploy';
type PlotCategory = 'diagnostics' | 'explainability' | 'curves' | 'raw';

// Mirrors apps/web/src/pages/ModelCard.tsx so behaviour stays consistent
// across the two model-detail surfaces.
const PLOT_CATEGORIES: Record<string, Record<PlotCategory, string[]>> = {
  classification: {
    diagnostics: ['confusion_matrix', 'roc_curve', 'pr_curve', 'class_distribution'],
    explainability: ['feature_importance', 'permutation_importance'],
    curves: ['calibration_curve', 'threshold_curve', 'lift_curve', 'gain_curve'],
    raw: [],
  },
  regression: {
    diagnostics: ['prediction_error', 'residuals', 'residuals_distribution'],
    explainability: ['feature_importance', 'permutation_importance'],
    curves: ['learning_curve'],
    raw: [],
  },
  clustering: {
    diagnostics: ['cluster_distribution', 'silhouette_plot'],
    explainability: [],
    curves: ['elbow_curve', 'silhouette_curve'],
    raw: ['embedding_2d'],
  },
  anomaly: {
    diagnostics: ['score_distribution'],
    explainability: [],
    curves: [],
    raw: ['anomaly_map'],
  },
  time_series: {
    diagnostics: ['forecast', 'residual_diagnostics'],
    explainability: [],
    curves: ['decomposition', 'acf', 'pacf'],
    raw: [],
  },
};

const CATEGORY_LABEL = {
  diagnostics: 'plotCategories.diagnostics',
  explainability: 'plotCategories.explainability',
  curves: 'plotCategories.curves',
  raw: 'plotCategories.raw',
} as const satisfies Record<PlotCategory, string>;

// Snapshot keys we want to surface on the Overview page, in display
// order. Anything else stays under the Artifact tab's "raw snapshot"
// dump (which we keep terse — most users don't need the long tail).
const SNAPSHOT_FIELDS = [
  { key: 'task', label: 'trialDetail.context.task' },
  { key: 'target', label: 'trialDetail.context.target' },
  { key: 'sklearn_dataset', label: 'trialDetail.context.sklearnDataset' },
  { key: 'data_source_id', label: 'trialDetail.context.dataset' },
  { key: 'plan', label: 'trialDetail.context.plan' },
  { key: 'train_size', label: 'trialDetail.context.trainSize' },
  { key: 'fold', label: 'trialDetail.context.folds' },
  { key: 'session_id', label: 'trialDetail.context.seed' },
] as const satisfies readonly { key: string; label: string }[];
type SnapshotLabel = (typeof SNAPSHOT_FIELDS)[number]['label'];

// ─────────────────────────────────────────────── helpers

function formatMetric(v: unknown): string {
  if (typeof v === 'number') return formatMetricValue(v);
  if (v == null) return EMPTY_VALUE;
  return String(v);
}

/** Big number of a KPI card: compact when huge, shrinks and wraps instead of overflowing. */
function KpiValue({ value }: { value: unknown }) {
  const { text, title } =
    typeof value === 'number' ? formatMetricCompact(value) : { text: formatMetric(value), title: undefined };
  return (
    <div
      title={title}
      data-testid="kpi-value"
      className="mt-1 break-words text-[clamp(1.125rem,2.2vw,1.5rem)] font-semibold leading-tight text-ink-900 dark:text-ink-50 tabular-nums"
    >
      {text}
    </div>
  );
}

function formatParam(v: unknown): string {
  if (v == null) return 'None';
  if (typeof v === 'string') return v || "''";
  if (typeof v === 'number' || typeof v === 'boolean') return String(v);
  try {
    const json = JSON.stringify(v);
    return json.length > 80 ? `${json.slice(0, 77)}…` : json;
  } catch {
    return String(v);
  }
}

// ─────────────────────────────────────────────── page

/** Engine metric names ("Prec.", "ACCURACY") in the interface language; unknown ones as sent. */
function useMetricName(): (k: string) => string {
  const { t } = useTranslation('runs');
  return (k) =>
    (t as unknown as (key: string, o: { defaultValue: string }) => string)(
      `metricNames.${metricSlug(k)}`,
      { defaultValue: k },
    );
}

/** `/runs/:runId/trials/:trialId`: a model opened from the history. */
export function TrialDetail() {
  const { runId = '', trialId = '' } = useParams<{
    runId: string;
    trialId: string;
  }>();
  return <TrialView runId={runId} trialId={trialId} />;
}

/**
 * The route of that page: a model of a pipeline's run opens inside that pipeline (its Results
 * step), so old links land there; a run without a pipeline keeps this page.
 */
export function TrialRoute() {
  const { runId = '', trialId = '' } = useParams<{ runId: string; trialId: string }>();
  const [params] = useSearchParams();
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
  });
  const home = run.data ? openInPipelineHref(run.data) : null;
  if (run.isLoading) {
    return (
      <p role="status" className="py-6 text-sm text-ink-500 dark:text-ink-400">
        …
      </p>
    );
  }
  if (home) {
    const rest = new URLSearchParams(params);
    rest.set('model', trialId);
    return <Navigate replace to={`${home}&${rest.toString()}`} />;
  }
  return <TrialDetail />;
}

/** One trained model; also shown inside its pipeline (Results step). */
export function TrialView({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('runs');
  // "Who should get the discount?" opens Uplift with the offer column already named.
  const [search] = useSearchParams();
  const metricName = useMetricName();
  const links = useRunLinks();
  const qc = useQueryClient();

  const trial = useQuery({
    queryKey: ['runs', runId, 'trials', trialId],
    queryFn: () => runsApi.trial(runId, trialId),
    enabled: !!runId && !!trialId,
  });

  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
  });

  // Project viewers cannot tune, ensemble or promote: hide those actions
  // (the API refuses them with 403 regardless).
  const { canEdit } = useProjectAccess(run.data?.project_id);

  const task = (run.data?.snapshot as { task?: TaskType } | null)?.task ??
    (trial.data?.task as TaskType | undefined);
  const models = useQuery({
    queryKey: ['describe', 'models', task],
    queryFn: () => describeApi.models(task!),
    enabled: !!task,
    staleTime: 10 * 60 * 1000,
  });

  const friendlyName = useMemo(() => {
    const id = trial.data?.model_id;
    if (!id) return '';
    const card = (models.data ?? []).find((m) => m.id === id);
    return card?.name ?? id;
  }, [models.data, trial.data?.model_id]);

  // Sections are URL tabs (`?tab=`), so a section (e.g. Model card) is linkable.
  const tdForTabs = trial.data;
  const tab = useUrlTab<Tab>({
    tabs: [
      { value: 'overview', label: t('trialDetail.tabs.overview') },
      ...(['clustering', 'anomaly'].includes(String(task)) ? [] : [{ value: 'impact' as const, label: t('trialDetail.tabs.impact') }]),
      { value: 'pipeline', label: t('trialDetail.tabs.pipeline'), badge: tdForTabs?.pipeline_steps?.length || 0 },
      { value: 'params', label: t('trialDetail.tabs.params'), badge: Object.keys(tdForTabs?.params ?? {}).length },
      { value: 'plots', label: t('trialDetail.tabs.plots'), badge: tdForTabs?.available_plots?.length || 0 },
      { value: 'predict', label: t('trialDetail.tabs.predict') },
      ...(['classification', 'regression'].includes(String(task)) ? [{ value: 'whatif' as const, label: t('trialDetail.tabs.whatif') }] : []),
      ...(['classification', 'regression'].includes(String(task)) ? [{ value: 'rai' as const, label: t('trialDetail.tabs.rai') }] : []),
      { value: 'validation', label: t('trialDetail.tabs.validation') },
      { value: 'modelCard', label: t('trialDetail.tabs.modelCard') },
      ...(['classification', 'regression'].includes(String(task)) ? [{ value: 'fairness' as const, label: t('trialDetail.tabs.fairness') }] : []),
      ...(['classification', 'regression'].includes(String(task)) ? [{ value: 'uplift' as const, label: t('trialDetail.tabs.uplift') }] : []),
      ...(['classification', 'regression', 'time_series'].includes(String(task)) ? [{ value: 'backtest' as const, label: t('trialDetail.tabs.backtest') }] : []),
      { value: 'artifact', label: t('trialDetail.tabs.artifact') },
      { value: 'deploy', label: t('runResults.deployTab') },
    ],
    // Inside a pipeline `?tab=` belongs to its results.
    param: links.embedded ? 'mtab' : 'tab',
    'aria-label': t('trialDetail.sectionsAria'),
  });

  // For "vs Best" deltas: pull all trials of this run and locate the
  // winner. Cheap — same query the parent run page uses.
  const trialsList = useQuery({
    queryKey: ['runs', runId, 'trials'],
    queryFn: () => runsApi.trials(runId),
    enabled: !!runId,
    staleTime: 60_000,
  });

  // ─── compare dialog ─────────────────────────────────────────────
  const [compareOpen, setCompareOpen] = useState(false);

  // ─── trial action dialogs (tune / ensemble) ────────────────────
  const [tuneOpen, setTuneOpen] = useState(false);
  const [ensembleOpen, setEnsembleOpen] = useState(false);
  const [calibrateOpen, setCalibrateOpen] = useState(false);

  // ─── event log drawer ──────────────────────────────────────────
  // Same drawer the run page uses. Tune / Ensemble pop it open on
  // submit so the user immediately sees their action's events
  // streaming — same UX as the compare run.
  const [logOpen, setLogOpen] = useState(false);

  // ─── registry-promote dialog (Phase 7) ─────────────────────────
  // Distinct from the legacy ``Promote`` (which creates a Pipeline
  // row). This one creates a versioned RegisteredModelVersion via
  // the Phase 7 registry. Pre-existing legacy Promote stays for
  // now — both buttons live side-by-side so users can choose.

  // ─── promote dialog ─────────────────────────────────────────────
  const [promoteOpen, setPromoteOpen] = useState(false);
  const [promoteName, setPromoteName] = useState('');
  const promoteId = useId();
  const [promoteDesc, setPromoteDesc] = useState('');
  // The server proposes a name with the algorithm and recipe in it, free of clashes.
  const promoteSuggestion = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'promote-suggestion'],
    queryFn: () => runsApi.promoteSuggestion(runId, trialId),
    enabled: promoteOpen,
    staleTime: 0,
    retry: false,
  });
  const suggestedName = promoteSuggestion.data?.name;
  useEffect(() => {
    if (promoteOpen && suggestedName) setPromoteName((cur) => cur || suggestedName);
  }, [promoteOpen, suggestedName]);
  const promote = useMutation({
    mutationFn: () =>
      runsApi.trialPromote(runId, trialId, {
        name: promoteName.trim(),
        description: promoteDesc.trim() || undefined,
      }),
    onSuccess: () => {
      setPromoteOpen(false);
      setPromoteName('');
      setPromoteDesc('');
      // Refresh: this trial (back-link), the trials list (pill on the
      // sibling rows), and any cached pipeline list (so the parent run
      // page's "Promoted pipelines" section picks up the new row
      // without a full reload).
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials', trialId] });
      qc.invalidateQueries({ queryKey: ['pipelines'] });
    },
  });

  const unpromote = useMutation({
    mutationFn: () => runsApi.trialUnpromote(runId, trialId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials', trialId] });
      qc.invalidateQueries({ queryKey: ['pipelines'] });
    },
  });

  // ─── delete the trial (refused with 409 while a pipeline references it)
  const nav = useNavigate();
  const remove = useMutation({
    mutationFn: () => trialsApi.delete(trialId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      qc.invalidateQueries({ queryKey: ['runs', runId] });
      qc.removeQueries({ queryKey: ['runs', runId, 'trials', trialId] });
      nav(links.results(runId), { replace: true });
    },
  });

  // "vs Best" deltas — best is the trial flagged is_best, not just
  // rank 1, since leaderboard order can disagree in edge cases.
  // MUST be called above any early returns to satisfy hooks rules.
  const bestMetrics = useMemo(() => {
    const items = trialsList.data?.items ?? [];
    const best = items.find((x) => x.is_best);
    return best?.metrics ?? null;
  }, [trialsList.data]);

  if (trial.isPending) {
    return <div className="card text-sm text-ink-500 dark:text-ink-400">{t('trialDetail.loading')}</div>;
  }
  if (trial.error || !trial.data) {
    return (
      <div role="alert" className="card flex flex-wrap items-center justify-between gap-3 text-sm text-danger-700 dark:text-danger-400">
        <span>{t('trialDetail.loadError', { error: errorMessage(trial.error) })}</span>
        <Button onClick={() => void trial.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
      </div>
    );
  }

  const td = trial.data;
  const canRunActions = td.has_artifact && run.data?.status === 'succeeded';
  const numericMetrics = Object.entries(td.metrics).filter(
    ([, v]) => typeof v === 'number',
  ) as [string, number][];
  const primaryMetric = numericMetrics[0]?.[0] ?? '';
  const finalEstimatorParams = Object.entries(td.params ?? {}).sort(([a], [b]) =>
    a.localeCompare(b),
  );

  return (
    <div className="space-y-8">
      {/* ─── Header: one primary, Compare + Improve, the rest in the overflow ─── */}
      <PageHeader
        title={friendlyName || td.model_id}
        level={links.embedded ? 2 : 1}
        breadcrumb={links.embedded ? null : undefined}
        status={
          <span className="inline-flex flex-wrap items-center gap-2 align-middle">
            <span className={`pill-${td.is_best ? 'success' : 'neutral'} capitalize`}>
              {td.is_best
                ? t('trialDetail.rankBest', { rank: rankLabel(td, t) })
                : rankLabel(td, t)}
            </span>
            {td.kind && td.kind !== 'compare' && (
              <span
                className={`${TRIAL_KIND_CHIP[td.kind]} capitalize`}
                title={
                  td.parent_trial_ids && td.parent_trial_ids.length > 0
                    ? t('trialDetail.builtFrom', { count: td.parent_trial_ids.length })
                    : t(`trialKind.${td.kind}`)
                }
              >
                {t(`trialKind.${td.kind}`)}
              </span>
            )}
            {td.fitted_pipeline_id && (
              <span className="pill-accent">{t('trialDetail.promoted')}</span>
            )}
          </span>
        }
        actions={
          <span className="inline-flex flex-wrap items-center gap-2">
            <ModelDownloadButton
              model={{
                runId,
                trialId,
                modelId: td.model_id,
                name: friendlyName || td.model_id,
                isBaseline: td.is_baseline,
                hasArtifact: td.has_artifact,
                sizeBytes: td.size_bytes,
              }}
            />
            <ModelReportButton
              model={{
                runId,
                trialId,
                modelId: td.model_id,
                name: friendlyName || td.model_id,
                isBaseline: td.is_baseline,
                hasArtifact: td.has_artifact,
              }}
            />
          </span>
        }
        primary={
          !canEdit
            ? undefined
            : td.fitted_pipeline_id
              ? { label: t('trialDetail.deploy'), icon: Rocket, onClick: () => tab.setValue('deploy') }
              : {
                  label: t('trialDetail.promote'),
                  icon: Check,
                  onClick: () => setPromoteOpen(true),
                  disabled: !canRunActions,
                  title: t('trialDetail.promoteHint'),
                }
        }
        secondary={[
          {
            label: t('trialDetail.compare'),
            icon: GitCompare,
            onClick: () => setCompareOpen(true),
            disabled: (trialsList.data?.items?.length ?? 0) <= 1,
            title: t('trialDetail.compareHint'),
          },
          ...(canEdit
            ? [
                {
                  label: t('trialDetail.improve'),
                  icon: Sparkles,
                  menu: [
                    {
                      label: t('trialDetail.tune'),
                      hint: t('trialDetail.tuneHint'),
                      disabled: !canRunActions,
                      onSelect: () => setTuneOpen(true),
                    },
                    {
                      label: t('trialDetail.optimize'),
                      hint: t('trialDetail.optimizeHint'),
                      disabled: !canRunActions || !run.data?.project_id || !['classification', 'regression'].includes(td.task ?? ''),
                      onSelect: () =>
                        nav(
                          `/workspaces/${run.data?.workspace_id}/projects/${run.data?.project_id}/optimization?run=${runId}&trial=${trialId}`,
                        ),
                    },
                    {
                      label: t('trialDetail.ensemble'),
                      hint: t('trialDetail.ensembleHint'),
                      disabled: !canRunActions,
                      onSelect: () => setEnsembleOpen(true),
                    },
                    ...(td.task === 'classification'
                      ? [
                          {
                            label: t('trialDetail.calibrate'),
                            hint: t('trialDetail.calibrateHint'),
                            disabled: !canRunActions,
                            onSelect: () => setCalibrateOpen(true),
                          },
                        ]
                      : []),
                  ] satisfies MenuEntry[],
                },
              ]
            : []),
        ]}
        overflow={[
          {
            label: t('trialDetail.exportCard'),
            icon: FileText,
            hint: t('trialDetail.exportCardHint'),
            onSelect: () => exportModelCard(td, friendlyName || td.model_id, t),
          },
          {
            label: t('eventStream.title'),
            icon: ScrollText,
            hint: t('trialDetail.eventLogHint'),
            onSelect: () => setLogOpen(true),
          },
          ...(canEdit && td.fitted_pipeline_id
            ? ([
                { type: 'separator' },
                {
                  label: unpromote.isPending ? t('trialDetail.withdrawing') : t('trialDetail.withdraw'),
                  icon: Undo2,
                  hint: t('trialDetail.withdrawHint'),
                  destructive: true,
                  disabled: unpromote.isPending,
                  onSelect: () => unpromote.mutate(),
                  confirm: {
                    title: t('trialDetail.withdraw'),
                    body: t('trialDetail.withdrawConfirm'),
                    confirmLabel: t('trialDetail.withdraw'),
                  },
                },
              ] satisfies MenuEntry[])
            : []),
          ...(canEdit
            ? ([
                { type: 'separator' },
                {
                  label: remove.isPending ? t('trialDetail.deleting') : t('trialDetail.delete'),
                  icon: Trash2,
                  hint: td.fitted_pipeline_id ? t('trialDetail.deleteBlocked') : undefined,
                  destructive: true,
                  disabled: !!td.fitted_pipeline_id || remove.isPending,
                  onSelect: () => remove.mutate(),
                  confirm: {
                    title: t('trialDetail.deleteTitle'),
                    body: t('trialDetail.deleteConfirm'),
                    confirmLabel: t('trialDetail.delete'),
                  },
                },
              ] satisfies MenuEntry[])
            : []),
        ]}
        tabs={<Tabs {...tab.tabsProps} />}
      />
      {td.parent_trial_ids && td.parent_trial_ids.length > 0 && (
        <ParentLineage runId={runId} parentTrialIds={td.parent_trial_ids} kind={td.kind} />
      )}
      {remove.error && (
        <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
          {t('trialDetail.deleteError', { error: errorMessage(remove.error) })}
        </p>
      )}
      {unpromote.error && (
          <p className="mt-2 text-xs text-danger-700 dark:text-danger-400">
            {t('trialDetail.withdrawError', { error: errorMessage(unpromote.error) })}
          </p>
        )}

      {/* ─── KPI strip ─── */}
      {numericMetrics.length > 0 && (
        <section>
          <div
            className="grid gap-3"
            style={{
              gridTemplateColumns:
                'repeat(auto-fit, minmax(160px, 1fr))',
            }}
          >
            {numericMetrics.slice(0, 10).map(([k, v]) => (
              <div
                key={k}
                className="rounded-xl border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 px-4 py-3"
              >
                <div className="text-xs font-medium text-ink-500 dark:text-ink-400">
                  {metricName(k)}
                  <span className="ml-1 inline-block align-middle normal-case tracking-normal">
                    <MetricHelp metric={k} />
                  </span>
                  {k === primaryMetric && (
                    <span className="ml-1 text-accent-500" title={t('trialDetail.primaryMetric')}>
                      <Star className="inline h-3 w-3 fill-current" aria-hidden />
                    </span>
                  )}
                </div>
                <KpiValue value={v} />
                <div className="mt-0.5 text-[10px] text-ink-500 dark:text-ink-400">
                  {ASCENDING_METRICS.has(k)
                    ? t('trialDetail.lowerBetter')
                    : t('trialDetail.higherBetter')}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ─── Tab panel (the tab bar lives in the header) ─── */}
      <section>
        <div {...tab.panelProps} className="pt-1">

        {tab.value === 'overview' && (
          <div className="mb-8">
            <ModelKeyCharts
              runId={runId}
              trialId={trialId}
              task={td.task ?? task ?? null}
              availablePlots={td.available_plots ?? []}
              model={friendlyName || td.model_id}
              onSeeAll={() => tab.setValue('plots')}
            />
          </div>
        )}
        {tab.value === 'overview' && (
          <OverviewTab
            runId={runId}
            trialId={trialId}
            tree={td.pipeline_tree ?? null}
            snapshot={td.run_snapshot ?? {}}
            metrics={td.metrics}
            bestMetrics={bestMetrics}
            isBest={td.is_best}
            notes={td.notes ?? null}
            fittedPipelineId={td.fitted_pipeline_id ?? null}
            modelName={friendlyName || td.model_id}
            run={run.data}
            canEdit={canEdit}
            kind={td.kind ?? 'compare'}
            params={td.params ?? {}}
            parentTrialIds={td.parent_trial_ids ?? []}
          />
        )}
        {tab.value === 'overview' && (
          <div className="mt-4">
            <TrialExplainCard trialId={trialId} />
          </div>
        )}
        {tab.value === 'pipeline' && (
          <>
            <RecipeApplied recipe={td.recipe} />
            <PipelineTab steps={td.pipeline_steps ?? []} />
          </>
        )}
        {tab.value === 'params' && <ParamsTab entries={finalEstimatorParams} />}
        {tab.value === 'plots' && (
          <PlotsTab
            runId={runId}
            trialId={trialId}
            availablePlots={td.available_plots ?? []}
            task={td.task ?? task ?? null}
          />
        )}
        {tab.value === 'predict' && (
          <PredictTab
            runId={runId}
            trialId={trialId}
            snapshot={td.run_snapshot ?? {}}
            inputSchema={td.input_schema ?? null}
          />
        )}
        {tab.value === 'whatif' && <WhatIfPanel target={{ kind: 'trial', runId, trialId }} />}
        {tab.value === 'rai' && <ResponsibleAIPanel runId={runId} trialId={trialId} onOpenTab={(v) => tab.setValue(v)} />}
        {tab.value === 'validation' && (
          <ValidationTab
            runId={runId}
            trialId={trialId}
            task={td.task ?? task ?? null}
          />
        )}
        {tab.value === 'modelCard' && <ModelCardPanel runId={runId} />}
        {tab.value === 'impact' && <ImpactPanel runId={runId} trialId={trialId} />}
        {tab.value === 'fairness' && (
          <>
            <FairnessPanel runId={runId} trialId={trialId} />
            <FairnessSummaryCard runId={runId} trialId={trialId} />
            {task === 'classification' && <MitigationPanel runId={runId} trialId={trialId} />}
            {task === 'classification' && (
              <FairnessDecisionPanel
                runId={runId}
                trialId={trialId}
                workspaceId={run.data?.workspace_id ?? td.workspace_id ?? null}
              />
            )}
          </>
        )}
        {tab.value === 'uplift' && <UpliftPanel runId={runId} preferTreatment={search.get('treatment') ?? undefined} />}
        {tab.value === 'backtest' && (
          <BacktestPanel
            target={{ kind: 'trial', runId, trialId }}
            workspaceId={run.data?.workspace_id ?? td.workspace_id}
            canWrite={canEdit}
          />
        )}
        {tab.value === 'artifact' && (
          <>
            <ArtifactTab trial={td} />
            <AgentArtifactsCard runId={runId} trialId={trialId} />
          </>
        )}
        {tab.value === 'deploy' && (
          <DeployExportPanel
            runId={runId}
            workspaceId={run.data?.workspace_id ?? td.workspace_id}
            trials={[
              {
                id: td.id,
                model_id: td.model_id,
                name: null,
                status: td.has_artifact ? 'succeeded' : 'unavailable',
                has_artifact: td.has_artifact,
                is_baseline: td.is_baseline,
              },
            ]}
            defaultTrialId={td.id}
          />
        )}
        </div>
      </section>

      {/* ─── Promote dialog — creates Pipeline + RegisteredModelVersion ─── */}
      <Dialog
        open={promoteOpen}
        onClose={() => setPromoteOpen(false)}
        title={t('trialDetail.promoteTitle')}
        description={t('trialDetail.promoteDescription')}
      >
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (promoteName.trim()) promote.mutate();
          }}
        >
          <div>
            <label htmlFor={`${promoteId}-name`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
              {t('fields.name', { ns: 'common' })}
            </label>
            <input
              id={`${promoteId}-name`}
              className="input"
              value={promoteName}
              onChange={(e) => setPromoteName(e.target.value)}
              placeholder={t('trialDetail.promoteNamePlaceholder')}
              required
            />
          </div>
          <div>
            <label htmlFor={`${promoteId}-desc`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
              {t('trialDetail.descriptionOptional')}
            </label>
            <textarea
              id={`${promoteId}-desc`}
              className="input"
              rows={2}
              value={promoteDesc}
              onChange={(e) => setPromoteDesc(e.target.value)}
            />
          </div>
          {promote.error && (
            <p className="text-xs text-danger-700 dark:text-danger-400">
              {errorMessage(promote.error)}
            </p>
          )}
          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setPromoteOpen(false)}
              data-dialog-close
            >
              {t('actions.cancel', { ns: 'common' })}
            </button>
            <button
              type="submit"
              className="btn-primary"
              disabled={!promoteName.trim() || promote.isPending}
            >
              {promote.isPending ? t('modelCard.promoting') : t('trialDetail.promote')}
            </button>
          </div>
        </form>
      </Dialog>

      {/* ─── Compare picker ─── */}
      <CompareDialog
        open={compareOpen}
        onClose={() => setCompareOpen(false)}
        runId={runId}
        currentTrialId={trialId}
        items={trialsList.data?.items ?? []}
      />

      {/* ─── Tune / Ensemble — both produce a new trial in this run.
          On submit we pop the event-log drawer right here so the user
          sees the tuning events streaming live (same UX as compare). The
          new trial row arrives via the polling on the trials query +
          the run page's trials table when they navigate back. ─── */}
      <TuneDialog
        open={tuneOpen}
        onClose={() => setTuneOpen(false)}
        onSubmitted={() => setLogOpen(true)}
        runId={runId}
        trialId={trialId}
        modelLabel={friendlyName || td.model_id}
        task={td.task}
        workspaceId={run.data?.workspace_id}
        projectId={run.data?.project_id}
      />
      <EnsembleDialog
        open={ensembleOpen}
        onClose={() => setEnsembleOpen(false)}
        onSubmitted={() => setLogOpen(true)}
        runId={runId}
        trialId={trialId}
        modelLabel={friendlyName || td.model_id}
      />
      <CalibrateDialog
        open={calibrateOpen}
        onClose={() => setCalibrateOpen(false)}
        onSubmitted={() => setLogOpen(true)}
        runId={runId}
        trialId={trialId}
        modelLabel={friendlyName || td.model_id}
      />

      {/* ─── Live event log drawer for this run. Anchored to the
          trial page so the user doesn't have to leave to watch the
          tune / ensemble action play out. ─── */}
      <EventLogDrawer
        runId={runId}
        open={logOpen}
        onClose={() => setLogOpen(false)}
      />
    </div>
  );
}

// ──────────────────────────────────────────────────────────── tabs

interface Step {
  index: number;
  name: string;
  class: string;
  module: string;
  params: Record<string, unknown>;
  is_estimator: boolean;
}

// ─── Overview tab ─────────────────────────────────────────────────

function OverviewTab({
  runId,
  trialId,
  tree,
  snapshot,
  metrics,
  bestMetrics,
  isBest,
  notes,
  fittedPipelineId,
  modelName: _modelName,
  run: _run,
  canEdit,
  kind,
  params,
  parentTrialIds,
}: {
  runId: string;
  trialId: string;
  tree: PipelineNode | null;
  snapshot: Record<string, unknown>;
  metrics: Record<string, number | string>;
  bestMetrics: Record<string, number> | null;
  isBest: boolean;
  notes: string | null;
  fittedPipelineId: string | null;
  modelName: string;
  canEdit: boolean;
  run: { workspace_id?: string | null; project_id?: string | null } | undefined;
  kind: string;
  params: Record<string, unknown>;
  parentTrialIds: string[];
}) {
  const links = useRunLinks();
  const { t } = useTranslation('runs');
  const metricName = useMetricName();
  // Build a per-metric delta vs the winner. Only show when this trial
  // isn't the best and the winner has a comparable numeric value.
  const deltas = useMemo(() => {
    if (isBest || !bestMetrics) return null;
    const out: { name: string; mine: number; best: number; delta: number; pct: number }[] = [];
    for (const [k, v] of Object.entries(metrics)) {
      if (typeof v !== 'number') continue;
      const b = bestMetrics[k];
      if (typeof b !== 'number' || b === 0) continue;
      const delta = v - b;
      const pct = (delta / Math.abs(b)) * 100;
      out.push({ name: k, mine: v, best: b, delta, pct });
    }
    return out;
  }, [metrics, bestMetrics, isBest]);

  type SnapshotEntry = { key: string; label: SnapshotLabel; value: unknown };
  const snapshotEntries: SnapshotEntry[] = SNAPSHOT_FIELDS.map(({ key, label }) => {
    const v = snapshot[key];
    return v == null || v === '' ? null : ({ key, label, value: v } as SnapshotEntry);
  }).filter((x): x is SnapshotEntry => x !== null);

  const dataSourceWsId = _run?.workspace_id ?? null;

  return (
    <div className="space-y-6">
      {/* Follow-on visualizations — only render when the trial actually
          came from a tune/blend/stack action. */}
      {trialNotes(params).length > 0 && (
        <section>
          <h2 className="h-section mb-3">{t('trialDetail.dataNotes')}</h2>
          <ul className="list-disc space-y-1 pl-5 text-[13px] text-ink-700 dark:text-ink-200">
            {trialNotes(params).map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </section>
      )}
      {params._series != null && typeof params._series === 'object' && (
        <SeriesResultsSection results={params._series as SeriesResults} />
      )}
      {/* automl: forecast backtest (time-series trials only) */}
      {String(snapshot.task) === 'time_series' && (<ForecastBacktestPanel runId={runId} trialId={trialId} />)}
      {['classification', 'regression', 'time_series'].includes(String(snapshot.task)) && (
        <TrialTools
          runId={runId}
          trialId={trialId}
          workspaceId={_run?.workspace_id ?? null}
          canEdit={canEdit}
          canChallenge={['classification', 'regression'].includes(String(snapshot.task))}
          modelId={_modelName}
        />
      )}
      {(kind === 'tuned' || params._tuning != null) && <TuneHistorySection params={params} />}
      {(kind === 'blended' || kind === 'stacked') && (
        <EnsembleContributionSection
          runId={runId}
          trialId={trialId}
          parentTrialIds={parentTrialIds}
          ownMetrics={metrics}
          kind={kind}
          snapshot={snapshot}
        />
      )}

      {/* Native React pipeline diagram. */}
      <section>
        <div className="flex items-baseline justify-between mb-3 gap-3 flex-wrap">
          <h2 className="h-section">{t('trialDetail.tabs.pipeline')}</h2>
          <p className="text-xs text-ink-500 dark:text-ink-400">{t('trialDetail.pipelineHint')}</p>
        </div>
        <PipelineDiagram tree={tree} />
      </section>

      {/* Promote history — only when this trial has been promoted. */}
      {fittedPipelineId && (
        <section>
          <h2 className="h-section mb-3">{t('trialDetail.promotion')}</h2>
          <PromoteHistoryCard
            pipelineId={fittedPipelineId}
            workspaceId={_run?.workspace_id ?? null}
            canDeploy={canEdit}
          />
        </section>
      )}

      {/* Notes — free-form annotation, saved with the Save button; read-only for viewers. */}
      <section>
        <h2 className="h-section mb-3">{t('trialDetail.notes')}</h2>
        <NotesCard runId={runId} trialId={trialId} initialNotes={notes} canEdit={canEdit} />
      </section>

      {/* Run context — what was actually fitted. */}
      {snapshotEntries.length > 0 && (
        <section>
          <h2 className="h-section mb-3">{t('trialDetail.runContext')}</h2>
          <div className="card">
            <dl className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-y-3 gap-x-6 text-sm">
              {snapshotEntries.map(({ key, label, value }) => {
                const isDataset =
                  key === 'data_source_id' &&
                  typeof value === 'string' &&
                  dataSourceWsId;
                return (
                  <div key={label}>
                    <dt className="text-xs text-ink-500 dark:text-ink-400 uppercase tracking-wide">
                      {t(label)}
                    </dt>
                    <dd className="mt-1 font-mono text-xs text-ink-900 dark:text-ink-50 break-all">
                      {isDataset ? (
                        <Link
                          to={
                            links.dataset ??
                            `/workspaces/${dataSourceWsId}/datasets/${value}/profile${
                              _run?.project_id ? `?project=${_run.project_id}` : ''
                            }`
                          }
                          className="text-accent-600 hover:underline"
                        >
                          {formatParam(value)}
                          <ArrowRight className="ml-1 inline h-3.5 w-3.5" aria-hidden />
                        </Link>
                      ) : (
                        formatParam(value)
                      )}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </div>
        </section>
      )}

      {/* vs Best metric deltas — only when this isn't the winner. */}
      {deltas && deltas.length > 0 && (
        <section>
          <h2 className="h-section mb-3">
            <WithHelp id="runs.vsBest">{t('trialDetail.vsBest')}</WithHelp>
            <span className="ml-2 text-xs text-ink-500 dark:text-ink-400 font-normal">
              {t('trialDetail.vsBestHint')}
            </span>
          </h2>
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2.5 text-left font-medium">{t('trialCompare.metric')}</th>
                  <th className="px-4 py-2.5 text-right font-medium tabular-nums">
                    {t('trialDetail.thisTrial')}
                  </th>
                  <th className="px-4 py-2.5 text-right font-medium tabular-nums">
                    {t('trialDetail.best')}
                  </th>
                  <th className="px-4 py-2.5 text-right font-medium tabular-nums">
                    <WithHelp id="runs.delta">{t('trialDetail.delta')}</WithHelp>
                  </th>
                </tr>
              </thead>
              <tbody>
                {deltas.map(({ name, mine, best, delta, pct }) => {
                  const lowerIsBetter = ASCENDING_METRICS.has(name);
                  // delta vs best: negative on a higher-is-better metric is bad,
                  // positive on a lower-is-better metric is bad.
                  const ahead = lowerIsBetter ? delta < 0 : delta > 0;
                  const equal = delta === 0;
                  return (
                    <tr
                      key={name}
                      className="border-t border-ink-200 dark:border-ink-800"
                    >
                      <td className="px-4 py-2 text-xs text-ink-700 dark:text-ink-300">
                        {metricName(name)}
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums text-ink-900 dark:text-ink-50">
                        {formatMetric(mine)}
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums text-ink-500 dark:text-ink-400">
                        {formatMetric(best)}
                      </td>
                      <td
                        className={`px-4 py-2 text-right font-mono tabular-nums ${
                          equal
                            ? 'text-ink-500 dark:text-ink-400'
                            : ahead
                              ? 'text-success-700 dark:text-success-400'
                              : 'text-danger-700 dark:text-danger-400'
                        }`}
                      >
                        {delta >= 0 ? '+' : ''}
                        {formatFixed(delta, 4)}
                        <span className="ml-2 text-[10px] text-ink-500 dark:text-ink-400">
                          ({pct >= 0 ? '+' : ''}
                          {formatNumber(pct / 100, {
                            style: 'percent',
                            minimumFractionDigits: 2,
                            maximumFractionDigits: 2,
                          })})
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

function PipelineTab({ steps }: { steps: Step[] }) {
  const { t } = useTranslation('runs');
  const { t: st } = useTranslation('studio');
  const [openIdx, setOpenIdx] = useState<number | null>(null);

  if (steps.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 px-6 py-10 text-center">
        <p className="text-sm text-ink-500 dark:text-ink-400">
          {t('trialDetail.pipelineUnavailable')}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {steps.map((step, idx) => {
        const open = openIdx === idx;
        const paramCount = Object.keys(step.params || {}).length;
        return (
          <div key={`${step.index}-${step.name}`} className="relative">
            {/* Connecting line between cards (skip after the last) */}
            {idx < steps.length - 1 && (
              <div
                className="absolute left-6 top-full h-2 w-px bg-ink-300 dark:bg-ink-700"
                aria-hidden
              />
            )}
            <div
              className={`group rounded-lg border bg-white dark:bg-ink-900 transition-shadow ${
                step.is_estimator
                  ? 'border-accent-300 dark:border-accent-500/40 ring-1 ring-accent-300/30 dark:ring-accent-500/15'
                  : 'border-ink-200 dark:border-ink-800'
              } hover:shadow-sm`}
            >
              <button
                type="button"
                onClick={() => setOpenIdx(open ? null : idx)}
                className="w-full flex items-center gap-3 px-4 py-3 text-left"
                aria-expanded={open}
              >
                {/* Index dot */}
                <div
                  className={`flex-shrink-0 h-8 w-8 rounded-full flex items-center justify-center text-xs font-semibold tabular-nums ${
                    step.is_estimator
                      ? 'bg-accent-500 text-white'
                      : 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-200'
                  }`}
                >
                  {step.index + 1}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-sm font-medium text-ink-900 dark:text-ink-50 truncate">
                      {plainStepName(step, st as unknown as (k: string) => string)}
                    </span>
                    {step.is_estimator && (
                      <span className="pill-accent">{t('trialDetail.estimator')}</span>
                    )}
                  </div>
                </div>
                <div className="text-xs text-ink-500 dark:text-ink-400 flex-shrink-0 flex items-center gap-2">
                  <span>{t('trialDetail.paramCount', { count: paramCount })}</span>
                  <svg
                    width="14"
                    height="14"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    className={`transition-transform ${open ? 'rotate-180' : ''}`}
                    aria-hidden
                  >
                    <polyline points="6 9 12 15 18 9" />
                  </svg>
                </div>
              </button>
              {open && (
                <div className="border-t border-ink-200 dark:border-ink-800 px-4 py-3 bg-ink-50/50 dark:bg-ink-950/30">
                  {paramCount === 0 ? (
                    <p className="text-xs text-ink-500 dark:text-ink-400">
                      {t('trialDetail.noStepParams')}
                    </p>
                  ) : (
                    <div className="overflow-x-auto">
                      <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">
                        <span>{st('diagram.technicalName')}</span> <span className="font-mono">{step.class}</span>
                      </p>
                      <table className="w-full text-xs">
                        <tbody>
                          {Object.entries(step.params)
                            .sort(([a], [b]) => a.localeCompare(b))
                            .map(([k, v]) => (
                              <tr
                                key={k}
                                className="border-b border-ink-200/60 dark:border-ink-800/60 last:border-0"
                              >
                                <td className="py-1.5 pr-4 font-mono text-ink-600 dark:text-ink-400 align-top w-1/3">
                                  {k}
                                </td>
                                <td className="py-1.5 font-mono text-ink-900 dark:text-ink-50 break-all">
                                  {formatParam(v)}
                                </td>
                              </tr>
                            ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ParamsTab({ entries }: { entries: [string, unknown][] }) {
  const { t } = useTranslation('runs');
  if (entries.length === 0) {
    return <p className="text-sm text-ink-500 dark:text-ink-400">{t('trialDetail.noParams')}</p>;
  }
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-sm">
        <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
          <tr>
            <th className="px-4 py-2.5 text-left font-medium w-1/3">
              {t('trialDetail.parameter')}
            </th>
            <th className="px-4 py-2.5 text-left font-medium">{t('trialDetail.value')}</th>
          </tr>
        </thead>
        <tbody>
          {entries.map(([k, v]) => (
            <tr
              key={k}
              className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
            >
              <td className="px-4 py-2 font-mono text-xs text-ink-700 dark:text-ink-300">
                {k}
              </td>
              <td className="px-4 py-2 font-mono text-xs text-ink-900 dark:text-ink-50 break-all">
                {formatParam(v)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─── Plots tab ────────────────────────────────────────────────────

function PlotsTab({
  runId,
  trialId,
  availablePlots,
  task,
}: {
  runId: string;
  trialId: string;
  availablePlots: string[];
  task: string | null;
}) {
  const { t } = useTranslation('runs');
  // Fall back to the registry only if the detail endpoint didn't surface
  // available plots (e.g. older row, missing task).
  const registry = useQuery({
    queryKey: ['plots', 'registry'],
    queryFn: () => plotsApi.registry(),
    enabled: availablePlots.length === 0 && !!task,
    staleTime: 60 * 60 * 1000,
  });

  const kinds: string[] = useMemo(
    () =>
      availablePlots.length > 0
        ? availablePlots
        : (registry.data?.tasks?.[task ?? ''] ?? []),
    [availablePlots, registry.data, task],
  );

  // Group plots into the same buckets ModelCard uses, then drop empty
  // buckets. We only show kinds that are actually registered for the
  // task — that way a model the engine doesn't yet plot for renders an
  // empty section instead of a broken card.
  const groups = useMemo<{ key: PlotCategory; label: string; kinds: string[] }[]>(() => {
    const dispatch = task ? PLOT_CATEGORIES[task] : null;
    if (!dispatch) {
      return kinds.length > 0
        ? [{ key: 'diagnostics', label: t('trialDetail.tabs.plots'), kinds }]
        : [];
    }
    const present = new Set(kinds);
    const out: { key: PlotCategory; label: string; kinds: string[] }[] = [];
    (Object.keys(dispatch) as PlotCategory[]).forEach((cat) => {
      const filtered = dispatch[cat].filter((k) => present.has(k));
      if (filtered.length > 0) {
        out.push({ key: cat, label: t(CATEGORY_LABEL[cat]), kinds: filtered });
      }
    });
    // Catch any kinds the engine reports but we haven't categorised — show
    // them under "Other" so nothing silently disappears as the registry grows.
    const known = new Set(out.flatMap((g) => g.kinds));
    const orphans = kinds.filter((k) => !known.has(k));
    if (orphans.length > 0) {
      out.push({ key: 'raw', label: t('trialDetail.otherPlots'), kinds: orphans });
    }
    return out;
  }, [kinds, task, t]);

  const [active, setActive] = useState<PlotCategory>('diagnostics');
  const visible = groups.find((g) => g.key === active) ?? groups[0];

  if (!task) {
    return (
      <p className="text-sm text-ink-500 dark:text-ink-400">
        {t('trialDetail.plotsNoTask')}
      </p>
    );
  }
  if (groups.length === 0) {
    return (
      <p className="text-sm text-ink-500 dark:text-ink-400">
        <Trans
          t={t}
          i18nKey="trialDetail.plotsNone"
          values={{ task }}
          components={{ code: <code /> }}
        />
      </p>
    );
  }

  return (
    <div>
      <div className="mb-2 flex justify-end">
        <HelpTip id="runs.plots" />
      </div>
      {groups.length > 1 && (
        <div className="inline-flex rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-0.5 text-xs mb-4">
          {groups.map((g) => (
            <button
              key={g.key}
              type="button"
              onClick={() => setActive(g.key)}
              className={`px-3 py-1.5 rounded font-medium transition-colors ${
                (visible?.key ?? 'diagnostics') === g.key
                  ? 'bg-ink-900 text-white dark:bg-white dark:text-ink-900'
                  : 'text-ink-600 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50'
              }`}
            >
              {g.label}
              <span className="ml-1.5 text-ink-500 dark:text-ink-400">
                ({g.kinds.length})
              </span>
            </button>
          ))}
        </div>
      )}
      {visible?.key === 'curves' && task === 'classification' && (
        <GainsSummary runId={runId} trialId={trialId} />
      )}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {(visible?.kinds ?? []).map((k) => (
          <TrialPlotCard
            key={k}
            runId={runId}
            trialId={trialId}
            kind={k}
          />
        ))}
      </div>
    </div>
  );
}

function TrialPlotCard({
  runId,
  trialId,
  kind,
}: {
  runId: string;
  trialId: string;
  kind: string;
}) {
  const { t } = useTranslation('runs');
  const titleKey = plotTitleKey(kind);
  const q = useQuery<PlotEnvelope, Error>({
    queryKey: ['runs', runId, 'trials', trialId, 'plots', kind],
    queryFn: () => runsApi.trialPlot(runId, trialId, kind),
    staleTime: 60_000,
    retry: false,
  });

  // Drop the in-figure title — we render our own card title so the
  // Plotly title doesn't double up or eat vertical space.
  const figure = useMemo(() => {
    if (!q.data?.figure) return q.data?.figure;
    const layout = { ...(q.data.figure.layout ?? {}) };
    delete (layout as Record<string, unknown>).title;
    return { ...q.data.figure, layout };
  }, [q.data]);

  const plot = (
    <PlotlyFigure
      figure={figure}
      loading={q.isLoading}
      error={q.error ?? undefined}
      onRetry={() => q.refetch()}
      title={titleKey ? t(titleKey) : kind}
      height={300}
      hideToolbar
    />
  );
  if (!kind.toLowerCase().includes('shap')) return plot;
  return (
    <div className="space-y-1">
      <div className="flex justify-end">
        <HelpTip id="terms.shap" />
      </div>
      {plot}
    </div>
  );
}

// ─── Artifact tab ─────────────────────────────────────────────────

interface ArtifactTabTrial {
  size_bytes: number | null;
  sha256: string | null;
  stored_path: string | null;
  created_at: string | null;
}

function ArtifactTab({ trial }: { trial: ArtifactTabTrial }) {
  const { t } = useTranslation('runs');
  return (
    <div className="card">
      <dl className="grid grid-cols-1 sm:grid-cols-3 gap-y-3 gap-x-6 text-sm">
        <div>
          <dt className="inline-flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400 uppercase tracking-wide">
            {t('runResults.size')}
            <HelpTip id="runs.modelSize" />
          </dt>
          <dd className="mt-1 font-mono text-ink-900 dark:text-ink-50">
            {formatBytes(trial.size_bytes)}
          </dd>
        </div>
        <div className="sm:col-span-2">
          <dt className="text-xs text-ink-500 dark:text-ink-400 uppercase tracking-wide">
            <WithHelp id="runs.sha256">{t('trialDetail.sha256')}</WithHelp>
          </dt>
          <dd className="mt-1 font-mono text-xs text-ink-700 dark:text-ink-300 break-all">
            {trial.sha256 ?? EMPTY_VALUE}
          </dd>
        </div>
        <div className="sm:col-span-3">
          <dt className="text-xs text-ink-500 dark:text-ink-400 uppercase tracking-wide">
            {t('trialDetail.storedPath')}
          </dt>
          <dd className="mt-1 font-mono text-xs text-ink-700 dark:text-ink-300 break-all">
            {trial.stored_path ?? EMPTY_VALUE}
          </dd>
        </div>
        {trial.created_at && (
          <div className="sm:col-span-3">
            <dt className="text-xs text-ink-500 dark:text-ink-400 uppercase tracking-wide">
              {t('fields.created', { ns: 'common' })}
            </dt>
            <dd className="mt-1 text-xs text-ink-700 dark:text-ink-300">
              {formatDateTime(trial.created_at)}
            </dd>
          </div>
        )}
      </dl>
    </div>
  );
}

// ─── Promote history badge ──────────────────────────────────────

function PromoteHistoryCard({
  pipelineId,
  workspaceId,
  canDeploy,
}: {
  pipelineId: string;
  workspaceId: string | null;
  /** The page's project role (the same gate as the header actions). */
  canDeploy: boolean;
}) {
  const { t } = useTranslation('runs');
  const pipe = useQuery({
    queryKey: ['pipelines', pipelineId],
    queryFn: () => pipelinesApi.get(pipelineId),
    enabled: !!pipelineId,
  });
  const [deployOpen, setDeployOpen] = useState(false);

  if (pipe.isPending) {
    return <div className="card text-sm text-ink-500 dark:text-ink-400">{t('trialDetail.lookingUpPipeline')}</div>;
  }
  if (pipe.isError || !pipe.data) {
    return (
      <div role="alert" className="card flex flex-wrap items-center justify-between gap-3 text-sm text-danger-700 dark:text-danger-400">
        <span>{t('trialDetail.pipelineError', { error: errorMessage(pipe.error) })}</span>
        <Button onClick={() => void pipe.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
      </div>
    );
  }
  const p = pipe.data;
  return (
    <>
      <div className="card flex items-center justify-between gap-4 flex-wrap">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className="pill-accent">{t('trialDetail.promoted')}</span>
            <span className="text-sm font-semibold text-ink-900 dark:text-ink-50">
              {p.name}
            </span>
            <span className="text-xs text-ink-500 dark:text-ink-400 font-mono">
              {t('runDetail.version', { version: p.version })}
            </span>
          </div>
          {p.description && (
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">{p.description}</p>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {workspaceId && p.registered_model_id && (
            <Link
              to={`/workspaces/${workspaceId}/models/${p.registered_model_id}`}
              className="btn-ghost text-xs"
            >
              {t('runDetail.openInRegistry')}
            </Link>
          )}
          {canDeploy && (
            <button
              type="button"
              className="btn-primary text-sm"
              onClick={() => setDeployOpen(true)}
            >
              {t('runDetail.deploy')}
            </button>
          )}
        </div>
      </div>
      <DeployFromPipelineDialog
        open={deployOpen}
        onClose={() => setDeployOpen(false)}
        pipelineId={p.id}
        pipelineName={p.name}
        workspaceId={p.workspace_id}
      />
    </>
  );
}

// ─── Notes editor ───────────────────────────────────────────────

function NotesCard({
  runId,
  trialId,
  initialNotes,
  canEdit,
}: {
  runId: string;
  trialId: string;
  initialNotes: string | null;
  /** Viewers read the notes but cannot change them. */
  canEdit: boolean;
}) {
  const { t } = useTranslation('runs');
  const hintId = useId();
  const qc = useQueryClient();
  const [value, setValue] = useState(initialNotes ?? '');
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState(false);

  // Reset when the upstream trial query changes (e.g. switching trials).
  useEffect(() => {
    setValue(initialNotes ?? '');
    setDirty(false);
  }, [initialNotes]);

  // Unsaved notes: ask the browser to confirm before a reload / tab close.
  useEffect(() => {
    if (!dirty) return;
    const guard = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [dirty]);

  const save = useMutation({
    mutationFn: () =>
      runsApi.trialPatch(runId, trialId, { notes: value || null }),
    onSuccess: () => {
      setDirty(false);
      setSaved(true);
      window.setTimeout(() => setSaved(false), 1500);
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials', trialId] });
    },
  });

  return (
    <div className="card">
      <textarea
        className="input"
        rows={4}
        aria-label={t('trialDetail.notes')}
        aria-describedby={hintId}
        placeholder={t('trialDetail.notesPlaceholder')}
        value={value}
        readOnly={!canEdit}
        onChange={(e) => {
          setValue(e.target.value);
          setDirty(true);
        }}
      />
      <div className="mt-2 flex items-center justify-between gap-2">
        <p id={hintId} className="text-[11px] text-ink-500 dark:text-ink-400">
          {canEdit
            ? dirty
              ? t('trialDetail.notesUnsaved')
              : t('trialDetail.notesHint')
            : t('trialDetail.notesReadOnly')}
        </p>
        <div className="flex items-center gap-2">
          {save.error && (
            <span className="text-xs text-danger-700 dark:text-danger-400">
              {errorMessage(save.error)}
            </span>
          )}
          {saved && !dirty && (
            <span className="text-xs text-success-700 dark:text-success-400">{t('states.saved', { ns: 'common' })}</span>
          )}
          {canEdit && (
            <button
              type="button"
              className="btn-secondary text-sm"
              onClick={() => save.mutate()}
              disabled={!dirty || save.isPending}
            >
              {save.isPending
                ? t('states.saving', { ns: 'common' })
                : t('actions.save', { ns: 'common' })}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Model card export ──────────────────────────────────────────

/** Rank shown to users; the baseline reference trial is never ranked. */
function rankLabel(
  trial: { rank: number | null; is_baseline?: boolean },
  t: TFunction<'runs'>,
): string {
  if (trial.is_baseline) return t('trialsCard.baseline');
  return trial.rank != null ? t('trialCompare.rank', { rank: trial.rank }) : t('trialDetail.unranked');
}

interface ExportTrial {
  model_id: string;
  rank: number | null;
  is_best: boolean;
  is_baseline?: boolean;
  metrics: Record<string, number | string>;
  params: Record<string, unknown>;
  pipeline_steps?: Array<{
    name: string;
    class: string;
    module: string;
    is_estimator: boolean;
  }>;
  run_snapshot?: Record<string, unknown>;
  sha256: string | null;
  size_bytes: number | null;
  notes: string | null;
}

function buildModelCardMarkdown(tr: ExportTrial, modelName: string, t: TFunction<'runs'>): string {
  const lines: string[] = [];
  lines.push(`# ${t('modelCardExport.title', { model: modelName })}`);
  lines.push('');
  lines.push(`- **${t('modelCardExport.modelId')}:** \`${tr.model_id}\``);
  if (tr.is_baseline) {
    lines.push(`- **${t('modelCardExport.rank')}:** ${t('modelCardExport.baseline')}`);
  } else if (tr.rank != null) {
    lines.push(
      `- **${t('modelCardExport.rank')}:** #${tr.rank}${tr.is_best ? ` ${t('modelCardExport.bestSuffix')}` : ''}`,
    );
  }
  if (tr.sha256) lines.push(`- **SHA-256:** \`${tr.sha256}\``);
  if (tr.size_bytes != null)
    lines.push(
      `- **${t('modelCardExport.size')}:** ${t('modelCardExport.bytes', { n: formatInteger(tr.size_bytes) })}`,
    );
  lines.push('');
  if (tr.run_snapshot && Object.keys(tr.run_snapshot).length > 0) {
    lines.push(`## ${t('trialDetail.runContext')}`);
    lines.push('');
    for (const { key, label } of SNAPSHOT_FIELDS) {
      const v = tr.run_snapshot[key];
      if (v == null || v === '') continue;
      lines.push(`- **${t(label)}:** ${formatParam(v)}`);
    }
    lines.push('');
  }
  lines.push(`## ${t('trialCompare.metrics')}`);
  lines.push('');
  lines.push(`| ${t('trialCompare.metric')} | ${t('trialDetail.value')} |`);
  lines.push('|---|---|');
  for (const [k, v] of Object.entries(tr.metrics)) {
    if (typeof v === 'number') lines.push(`| ${k} | ${formatFixed(v, 4)} |`);
  }
  lines.push('');
  if (tr.pipeline_steps && tr.pipeline_steps.length > 0) {
    lines.push(`## ${t('trialDetail.tabs.pipeline')}`);
    lines.push('');
    for (const s of tr.pipeline_steps) {
      lines.push(
        `- ${t(s.is_estimator ? 'modelCardExport.stepEstimator' : 'modelCardExport.step', {
          name: `\`${s.name}\``,
          cls: s.class,
          module: `\`${s.module}\``,
        })}`,
      );
    }
    lines.push('');
  }
  if (tr.params && Object.keys(tr.params).length > 0) {
    lines.push(`## ${t('modelCardExport.hyperparameters')}`);
    lines.push('');
    lines.push(`| ${t('trialDetail.parameter')} | ${t('trialDetail.value')} |`);
    lines.push('|---|---|');
    for (const [k, v] of Object.entries(tr.params).sort(([a], [b]) =>
      a.localeCompare(b),
    )) {
      lines.push(`| \`${k}\` | \`${formatParam(v)}\` |`);
    }
    lines.push('');
  }
  if (tr.notes) {
    lines.push(`## ${t('trialDetail.notes')}`);
    lines.push('');
    lines.push(tr.notes);
    lines.push('');
  }
  return lines.join('\n');
}

function exportModelCard(trial: ExportTrial, modelName: string, t: TFunction<'runs'>) {
  const md = buildModelCardMarkdown(trial, modelName, t);
  const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safe = (modelName || 'model').replace(/[^a-zA-Z0-9._-]/g, '_');
  a.href = url;
  a.download = `${safe}-model-card.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

// ─── Compare picker ─────────────────────────────────────────────

interface TrialListItem {
  id: string;
  model_id: string;
  rank: number | null;
  is_best: boolean;
  is_baseline?: boolean;
}

function CompareDialog({
  open,
  onClose,
  runId,
  currentTrialId,
  items,
}: {
  open: boolean;
  onClose: () => void;
  runId: string;
  currentTrialId: string;
  items: TrialListItem[];
}) {
  const links = useRunLinks();
  const { t } = useTranslation('runs');
  const others = items.filter((x) => x.id !== currentTrialId);
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('trialDetail.compareTitle')}
      description={t('trialDetail.compareDescription')}
    >
      {others.length === 0 ? (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('trialDetail.compareEmpty')}</p>
      ) : (
        <ul className="divide-y divide-ink-200 dark:divide-ink-800 max-h-80 overflow-y-auto">
          {others.map((x) => (
            <li key={x.id}>
              <Link
                to={links.compare(runId, currentTrialId, x.id)}
                onClick={onClose}
                className="flex items-center justify-between gap-3 py-2 px-1 hover:bg-ink-50 dark:hover:bg-ink-950/40 rounded"
              >
                <div>
                  <div className="text-sm text-ink-900 dark:text-ink-50">
                    {x.model_id}
                  </div>
                  <div className="text-xs text-ink-500 dark:text-ink-400">
                    {x.is_best
                      ? t('trialDetail.rankBest', { rank: rankLabel(x, t) })
                      : rankLabel(x, t)}
                  </div>
                </div>
                <ArrowRight className="h-3.5 w-3.5 text-accent-600" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}

// ─── Predict tab ────────────────────────────────────────────────

function PredictTab({
  runId,
  trialId,
  snapshot,
  inputSchema,
}: {
  runId: string;
  trialId: string;
  snapshot: Record<string, unknown>;
  inputSchema: {
    columns: Array<{ name: string; dtype: string }>;
    sample_row: Record<string, unknown>;
    target: string | null;
  } | null;
}) {
  const { t } = useTranslation('runs');
  const inputHeadingId = useId();
  const target =
    inputSchema?.target ?? ((snapshot.target as string | undefined) ?? null);

  // Seed the textarea with a real holdout row so the user can press
  // "Run prediction" with no edits and see immediate results.
  const seedJson = useMemo(() => {
    if (inputSchema?.sample_row && Object.keys(inputSchema.sample_row).length > 0) {
      return JSON.stringify([inputSchema.sample_row], null, 2);
    }
    if (inputSchema?.columns?.length) {
      const empty: Record<string, unknown> = {};
      for (const c of inputSchema.columns) empty[c.name] = '';
      return JSON.stringify([empty], null, 2);
    }
    return JSON.stringify([{ feature_a: 0, feature_b: 0 }], null, 2);
  }, [inputSchema]);

  const [raw, setRaw] = useState<string>(seedJson);

  // Re-seed if the schema arrives after first render.
  useEffect(() => {
    setRaw(seedJson);
  }, [seedJson]);

  const predict = useMutation({
    mutationFn: async () => {
      let rows: Record<string, unknown>[];
      try {
        const parsed = JSON.parse(raw);
        rows = Array.isArray(parsed) ? parsed : [parsed];
      } catch (e) {
        throw new Error(
          t('predict.invalidJson', { error: e instanceof Error ? e.message : String(e) }),
        );
      }
      return runsApi.trialPredict(runId, trialId, { rows });
    },
  });

  const result = predict.data;
  const colCount = inputSchema?.columns.length ?? 0;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div className="card">
        <div className="flex items-center justify-between mb-2 gap-2 flex-wrap">
          <h2 id={inputHeadingId} className="text-sm font-semibold text-ink-900 dark:text-ink-50">
            {t('predict.inputRows')}
          </h2>
          <p className="text-[11px] text-ink-500 dark:text-ink-400">
            {colCount > 0 && t('predict.features', { count: colCount })}
            {target && (
              <>
                {colCount > 0 && ' · '}
                <Trans
                  t={t}
                  i18nKey="predict.targetExcluded"
                  values={{ target }}
                  components={{ code: <code className="font-mono" /> }}
                />
              </>
            )}
          </p>
        </div>
        {inputSchema?.columns && inputSchema.columns.length > 0 && (
          <details className="mb-2">
            <summary className="text-[11px] text-ink-500 dark:text-ink-400 cursor-pointer hover:text-ink-700 dark:hover:text-ink-300">
              {t('predict.schema')}
            </summary>
            <div className="mt-1 flex flex-wrap gap-1">
              {inputSchema.columns.map((c) => (
                <span
                  key={c.name}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-ink-50 dark:bg-ink-950/40 border border-ink-200 dark:border-ink-800 text-[11px] font-mono"
                >
                  <span className="text-ink-700 dark:text-ink-300">{c.name}</span>
                  <span className="text-ink-500 dark:text-ink-400">{c.dtype}</span>
                </span>
              ))}
            </div>
          </details>
        )}
        <textarea
          aria-labelledby={inputHeadingId}
          className="input font-mono text-xs"
          rows={14}
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          spellCheck={false}
        />
        <div className="mt-3 flex items-center justify-between gap-2">
          <button
            type="button"
            className="btn-ghost text-xs"
            onClick={() => setRaw(seedJson)}
          >
            {t('predict.reset')}
          </button>
          <button
            type="button"
            className="btn-primary"
            onClick={() => predict.mutate()}
            disabled={predict.isPending}
          >
            {predict.isPending ? t('predict.submitting') : t('predict.submit')}
          </button>
        </div>
        {predict.error && (
          <p className="mt-2 text-xs text-danger-700 dark:text-danger-400">
            {errorMessage(predict.error)}
          </p>
        )}
      </div>

      <div className="card">
        <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-2">
          {t('predict.predictions')}
        </h2>
        {!result ? (
          <p className="text-xs text-ink-500 dark:text-ink-400">{t('predict.empty')}</p>
        ) : (
          <PredictResultTable result={result} />
        )}
      </div>
    </div>
  );
}

function PredictResultTable({
  result,
}: {
  result: {
    predictions: (string | number | boolean | null)[];
    probabilities?: number[][];
    classes?: (string | number | boolean | null)[];
    scores?: number[];
  };
}) {
  const { t } = useTranslation('runs');
  const hasProba = Array.isArray(result.probabilities) && result.probabilities.length > 0;
  const classes = result.classes ?? [];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-ink-500 dark:text-ink-400 border-b border-ink-200 dark:border-ink-800">
          <tr>
            <th className="px-2 py-1.5 text-left font-medium">#</th>
            <th className="px-2 py-1.5 text-left font-medium">{t('predict.prediction')}</th>
            {hasProba &&
              classes.map((c, i) => (
                <th key={i} className="px-2 py-1.5 text-right font-medium tabular-nums">
                  {t('predict.probability', { cls: String(c) })}
                </th>
              ))}
            {!hasProba && result.scores && (
              <th className="px-2 py-1.5 text-right font-medium tabular-nums">
                {t('predict.score')}
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {result.predictions.map((p, i) => (
            <tr
              key={i}
              className="border-t border-ink-200 dark:border-ink-800"
            >
              <td className="px-2 py-1.5 text-ink-500 dark:text-ink-400 tabular-nums">{i + 1}</td>
              <td className="px-2 py-1.5 font-mono text-xs text-ink-900 dark:text-ink-50">
                {String(p)}
              </td>
              {hasProba &&
                result.probabilities![i]?.map((pp, j) => (
                  <td
                    key={j}
                    className="px-2 py-1.5 text-right font-mono tabular-nums text-ink-700 dark:text-ink-300"
                  >
                    {formatFixed(pp, 3)}
                  </td>
                ))}
              {!hasProba && result.scores && (
                <td className="px-2 py-1.5 text-right font-mono tabular-nums text-ink-700 dark:text-ink-300">
                  {result.scores[i] != null ? formatFixed(result.scores[i], 4) : EMPTY_VALUE}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─── Validation tab (CV + Cohorts) ─────────────────────────────

function ValidationTab({
  runId,
  trialId,
  task,
}: {
  runId: string;
  trialId: string;
  task: string | null;
}) {
  const { t } = useTranslation('runs');
  const { t: tv } = useTranslation('valreport');
  const [sub, setSub] = useState<'cv' | 'cohorts' | 'report'>('cv');
  return (
    <div>
      <div className="inline-flex flex-wrap rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-0.5 text-xs mb-4">
        {(['cv', 'cohorts', 'report'] as const).map((k) => (
          <button
            key={k}
            type="button"
            onClick={() => setSub(k)}
            className={`px-3 py-1.5 rounded font-medium transition-colors ${
              sub === k
                ? 'bg-ink-900 text-white dark:bg-white dark:text-ink-900'
                : 'text-ink-600 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50'
            }`}
          >
            {k === 'cv' ? t('validation.cv') : k === 'cohorts' ? t('validation.cohorts') : tv('subtab')}
          </button>
        ))}
      </div>
      {sub === 'cv' && <CVPanel runId={runId} trialId={trialId} task={task} />}
      {sub === 'cohorts' && <CohortPanel runId={runId} trialId={trialId} />}
      {sub === 'report' && <ValidationReportPanel scope={{ kind: 'trial', runId, trialId }} />}
    </div>
  );
}

function CVPanel({
  runId,
  trialId,
  task,
}: {
  runId: string;
  trialId: string;
  task: string | null;
}) {
  const { t } = useTranslation('runs');
  const [folds, setFolds] = useState(5);
  const cv = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'cv', folds],
    queryFn: () => runsApi.trialCv(runId, trialId, folds),
    enabled: !!runId && !!trialId,
    retry: false,
  });

  if (task && task !== 'classification' && task !== 'regression') {
    return (
      <p className="text-sm text-ink-500 dark:text-ink-400">
        <Trans
          t={t}
          i18nKey="validation.cvUnsupported"
          values={{ task }}
          components={{ code: <code /> }}
        />
      </p>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <p className="text-xs text-ink-500 dark:text-ink-400">
          {t('validation.cvHint')} <HelpTip id="runs.validation" />
        </p>
        <label className="text-xs text-ink-500 dark:text-ink-400 inline-flex items-center gap-2">
          {t('validation.folds')}
          <select
            className="input py-1 text-sm w-auto"
            value={folds}
            onChange={(e) => setFolds(Number(e.target.value))}
          >
            {[3, 5, 7, 10].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
      </div>
      {cv.isPending && (
        <div className="card text-sm text-ink-500 dark:text-ink-400">{t('validation.cvRunning')}</div>
      )}
      {cv.error && (
        <div className="card text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(cv.error)}
        </div>
      )}
      {cv.data && (
        <>
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">
                    <WithHelp id="runs.fold">{t('validation.fold')}</WithHelp>
                  </th>
                  {cv.data.scoring.map((m) => (
                    <th
                      key={m}
                      className="px-3 py-2 text-right font-medium tabular-nums"
                    >
                      <span className="inline-flex items-center gap-1">
                        {m}
                        <MetricHelp metric={m} />
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {cv.data.rows.map((row) => (
                  <tr
                    key={row.fold}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    <td className="px-3 py-2 font-mono text-xs text-ink-700 dark:text-ink-300">
                      #{row.fold}
                    </td>
                    {cv.data.scoring.map((m) => (
                      <td
                        key={m}
                        className="px-3 py-2 text-right font-mono tabular-nums text-ink-900 dark:text-ink-50"
                      >
                        {typeof row[m] === 'number' ? formatFixed(row[m], 4) : EMPTY_VALUE}
                      </td>
                    ))}
                  </tr>
                ))}
                <tr className="border-t border-ink-200 dark:border-ink-800 bg-ink-50/50 dark:bg-ink-950/30">
                  <td className="px-3 py-2 text-xs font-semibold text-ink-700 dark:text-ink-300">
                    {t('validation.meanStd')}
                  </td>
                  {cv.data.scoring.map((m) => {
                    const s = cv.data.summary[m];
                    return (
                      <td
                        key={m}
                        className="px-3 py-2 text-right font-mono tabular-nums text-ink-900 dark:text-ink-50"
                      >
                        {s ? `${formatFixed(s.mean, 4)} ± ${formatFixed(s.std, 4)}` : EMPTY_VALUE}
                      </td>
                    );
                  })}
                </tr>
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

function CohortPanel({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('runs');
  const [column, setColumn] = useState<string>('');
  // First fetch with empty column will 400 — only enable when chosen.
  const cohorts = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'cohorts', column],
    queryFn: () => runsApi.trialCohorts(runId, trialId, column),
    enabled: !!column,
    retry: false,
  });

  // Discovery probe: empty column → backend returns just available_columns.
  const probe = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'cohorts', '__probe__'],
    queryFn: () => runsApi.trialCohorts(runId, trialId, ''),
    enabled: !!runId && !!trialId,
    retry: false,
  });
  const availableColumns: string[] = (probe.data?.available_columns ??
    cohorts.data?.available_columns ??
    []) as string[];

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <label className="text-xs text-ink-500 dark:text-ink-400 inline-flex items-center gap-2">
          {t('validation.sliceBy')}
          <select
            className="input py-1 text-sm w-auto min-w-[12rem]"
            value={column}
            onChange={(e) => setColumn(e.target.value)}
          >
            <option value="">{t('validation.pickColumn')}</option>
            {availableColumns.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <p className="text-xs text-ink-500 dark:text-ink-400">
          {t('validation.cohortHint')} <HelpTip id="runs.cohorts" />
        </p>
      </div>
      {cohorts.isPending && column && (
        <div className="card text-sm text-ink-500 dark:text-ink-400">{t('validation.slicing')}</div>
      )}
      {cohorts.error && (
        <div className="card text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(cohorts.error)}
        </div>
      )}
      {cohorts.data && cohorts.data.rows.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
              <tr>
                <th className="px-3 py-2 text-left font-medium">{column}</th>
                <th className="px-3 py-2 text-right font-medium tabular-nums">
                  {t('validation.n')}
                </th>
                {Object.keys(cohorts.data.rows[0].metrics).map((m) => (
                  <th
                    key={m}
                    className="px-3 py-2 text-right font-medium tabular-nums"
                  >
                    <span className="inline-flex items-center gap-1">
                      {m}
                      <MetricHelp metric={m} />
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {cohorts.data.rows.map((row) => (
                <tr
                  key={row.value}
                  className="border-t border-ink-200 dark:border-ink-800"
                >
                  <td className="px-3 py-2 font-mono text-xs text-ink-700 dark:text-ink-300">
                    {row.value}
                  </td>
                  <td className="px-3 py-2 text-right font-mono tabular-nums text-ink-900 dark:text-ink-50">
                    {formatInteger(row.n)}
                  </td>
                  {Object.entries(row.metrics).map(([k, v]) => (
                    <td
                      key={k}
                      className="px-3 py-2 text-right font-mono tabular-nums text-ink-700 dark:text-ink-300"
                    >
                      {formatFixed(v, 4)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cohorts.data && cohorts.data.rows.length === 0 && (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('validation.noCohorts')}</p>
      )}
    </div>
  );
}

// ─── Tune optimization history ───────────────────────────────────
//
// The orchestrator stashes the search history on a tuned trial's params
// under `_cv_history` (mean_test_score + std_test_score + params per
// iteration) and the best params dict under `_best_params`. Both are
// optional — pre-session-27 tuned trials won't have them. Trials tuned during
// the run also carry `_tuning` (method, budget; for Bayesian search the trial
// budget, timeout, trials run and whether the timeout stopped it).

interface CvHistory {
  mean_test_score: (number | null)[];
  std_test_score: (number | null)[];
  params: Array<Record<string, unknown>>;
  /** Bayesian (optuna) history only: "complete" or "fail" per trial. */
  state?: string[];
}

interface TuningInfo {
  method?: string;
  n_trials?: number;
  timeout?: number;
  trials_run?: number;
  stopped_by_timeout?: boolean;
}

const TUNING_METHOD_LABEL = {
  random: 'tuning.method.random',
  grid: 'tuning.method.grid',
  optuna: 'tuning.method.optuna',
} as const;
type TuningMethodKey = (typeof TUNING_METHOD_LABEL)[keyof typeof TUNING_METHOD_LABEL];

/** One-line summary of how the search ran, from the stored `_tuning` only. */
function tuningSummary(info: TuningInfo | undefined, t: TFunction<'runs'>): string | null {
  if (!info?.method) return null;
  const key = (TUNING_METHOD_LABEL as Record<string, TuningMethodKey | undefined>)[info.method];
  const label = key ? t(key) : info.method;
  if (info.method !== 'optuna' || typeof info.trials_run !== 'number') return label;
  const hasBudget = typeof info.n_trials === 'number';
  const timeout =
    info.stopped_by_timeout && typeof info.timeout === 'number' ? info.timeout : null;
  const params = {
    label,
    count: info.trials_run,
    budget: info.n_trials,
    timeout: timeout ?? undefined,
  };
  if (hasBudget)
    return timeout != null
      ? t('tuning.summaryBudgetTimeout', params)
      : t('tuning.summaryBudget', params);
  return timeout != null ? t('tuning.summaryTimeout', params) : t('tuning.summary', params);
}

export function TuneHistorySection({ params }: { params: Record<string, unknown> }) {
  const { t } = useTranslation('runs');
  const history = params._cv_history as CvHistory | undefined;
  const bestParams = params._best_params as
    | Record<string, unknown>
    | undefined;
  const info = params._tuning as TuningInfo | undefined;
  const summary = tuningSummary(info, t);
  const fallback = (
    params._tuning_fallback as
      | { params?: { combinations: number | null; limit: number; n_iter: number } }
      | undefined
  )?.params;
  const optuna = info?.method === 'optuna';
  const step = optuna ? t('tuning.trial') : t('tuning.iteration');
  const failed = history?.state?.filter((s) => s === 'fail').length ?? 0;
  // Plotly does not read Tailwind's `dark` class: pick zinc tones per theme.
  const plot = usePlotlyTheme();

  // Compute running-best for the orange overlay — what the search
  // *would* have returned if it stopped at each iteration.
  const xs: number[] = [];
  const meanY: number[] = [];
  const stdHi: number[] = [];
  const stdLo: number[] = [];
  const runningBest: number[] = [];
  if (history?.mean_test_score) {
    let best = Number.NEGATIVE_INFINITY;
    history.mean_test_score.forEach((v, i) => {
      if (typeof v !== 'number') return;
      xs.push(i + 1);
      meanY.push(v);
      const s = history.std_test_score?.[i];
      const std = typeof s === 'number' ? s : 0;
      stdHi.push(v + std);
      stdLo.push(v - std);
      if (v > best) best = v;
      runningBest.push(best);
    });
  }

  const chartData: Plotly.Data[] = [
    // Confidence band (std)
    {
      x: [...xs, ...[...xs].reverse()],
      y: [...stdHi, ...[...stdLo].reverse()],
      fill: 'toself',
      fillcolor: PLOT_COLORS.primaryBand,
      line: { color: 'transparent' },
      hoverinfo: 'skip',
      showlegend: false,
      type: 'scatter',
    },
    // Per-iteration mean score (dots + line)
    {
      x: xs,
      y: meanY,
      mode: 'lines+markers',
      name: t('tuning.cvScore'),
      line: { color: PLOT_COLORS.primary, width: 2 },
      marker: {
        color: PLOT_COLORS.primary,
        size: 6,
      },
      hovertemplate: `${optuna ? t('tuning.hoverTrial') : t('tuning.hoverIteration')}<extra></extra>`,
    },
    // Running best — the orange "if we stopped here" line
    {
      x: xs,
      y: runningBest,
      mode: 'lines',
      name: t('tuning.bestSoFar'),
      line: {
        color: PLOT_COLORS.reference,
        width: 2,
        dash: 'dash',
      },
      hovertemplate: `${optuna ? t('tuning.hoverBestTrial') : t('tuning.hoverBestIteration')}<extra></extra>`,
    },
  ];
  const chartLayout: Partial<Plotly.Layout> = {
    height: 280,
    margin: { l: 44, r: 12, t: 8, b: 36 },
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    font: {
      family: plot.fontFamily,
      size: 11,
      color: plot.fontColor,
    },
    xaxis: {
      title: { text: step, standoff: 6 },
      gridcolor: plot.gridColor,
      zerolinecolor: plot.gridColor,
    },
    yaxis: {
      title: { text: t('tuning.cvScore'), standoff: 6 },
      gridcolor: plot.gridColor,
      zerolinecolor: plot.gridColor,
      tickformat: '.3f',
    },
    legend: {
      orientation: 'h',
      y: 1.1,
      x: 0,
    },
  };

  return (
    <section>
      <h2 className="h-section mb-1">
        <WithHelp id="runs.tuning">{t('tuning.title')}</WithHelp>
      </h2>
      {fallback && (
        <p className="mb-2 text-xs text-amber-700 dark:text-amber-400" data-testid="grid-fallback-note">
          {fallback.combinations != null
            ? t('tuning.gridFallback', {
                combinations: fallback.combinations,
                limit: fallback.limit,
                n_iter: fallback.n_iter,
              })
            : t('tuning.gridFallbackNoGrid', { n_iter: fallback.n_iter })}
        </p>
      )}
      {summary && (
        <p className="mb-3 text-xs text-ink-500 dark:text-ink-400">
          {summary}
          {failed > 0 && ` ${t('tuning.failedNotPlotted', { count: failed })}`}
        </p>
      )}
      <div className={`grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-4 ${summary ? '' : 'mt-2'}`}>
        <div className="card p-3">
          {xs.length > 0 ? (
            <ChartTextAlternative
              data={chartData}
              layout={chartLayout}
              title={t('tuning.title')}
            >
              <Plot
                data={chartData}
                layout={chartLayout}
                config={{ displayModeBar: false, responsive: true }}
                style={{ width: '100%' }}
                useResizeHandler
              />
            </ChartTextAlternative>
          ) : (
            <p className="text-sm text-ink-500 dark:text-ink-400 px-2 py-8 text-center">
              {t('tuning.noHistory')}
            </p>
          )}
        </div>
        <aside className="card">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50 mb-2">
            {t('tuning.bestParams')}
          </h3>
          {bestParams && Object.keys(bestParams).length > 0 ? (
            <dl className="space-y-1.5 text-xs">
              {Object.entries(bestParams)
                .sort(([a], [b]) => a.localeCompare(b))
                .map(([k, v]) => (
                  <div
                    key={k}
                    className="flex items-baseline justify-between gap-3 border-b border-ink-100 dark:border-ink-800/60 pb-1 last:border-0"
                  >
                    <dt className="font-mono text-ink-500 dark:text-ink-400">{k}</dt>
                    <dd className="font-mono text-ink-900 dark:text-ink-50 truncate">
                      {String(v)}
                    </dd>
                  </div>
                ))}
            </dl>
          ) : (
            <p className="text-xs text-ink-500 dark:text-ink-400">
              {t('tuning.noBestParams')}
            </p>
          )}
        </aside>
      </div>
    </section>
  );
}

// ─── Blend / Stack contribution chart ────────────────────────────
//
// For ensemble trials, render a side-by-side comparison of every parent
// trial's primary metric against the new ensemble's. Helps users see
// whether the combo actually beat its bases (the whole point of
// ensembling) without flipping back to the leaderboard.

function EnsembleContributionSection({
  runId,
  trialId: _trialId,
  parentTrialIds,
  ownMetrics,
  kind,
  snapshot,
}: {
  runId: string;
  trialId: string;
  parentTrialIds: string[];
  ownMetrics: Record<string, number | string>;
  kind: string;
  snapshot?: Record<string, unknown>;
}) {
  const { t } = useTranslation('runs');
  // Plotly does not read Tailwind's `dark` class: pick zinc tones per theme.
  const plot = usePlotlyTheme();
  const trialsList = useQuery({
    queryKey: ['runs', runId, 'trials'],
    queryFn: () => runsApi.trials(runId),
    enabled: !!runId,
    staleTime: 30_000,
  });

  const cardsTask = snapshot?.task as TaskType | undefined;
  const metricCards = useQuery({
    queryKey: ['describe', 'metrics', cardsTask],
    queryFn: () => describeApi.metrics(cardsTask!),
    enabled: !!cardsTask,
    staleTime: 10 * 60 * 1000,
  });

  const parents = useMemo(() => {
    const byId: Record<string, { id: string; model_id: string; metrics: Record<string, number | string> }> = {};
    for (const item of trialsList.data?.items ?? []) byId[item.id] = item;
    return parentTrialIds.map((id) => byId[id]).filter(Boolean);
  }, [trialsList.data, parentTrialIds]);

  if (parents.length === 0) return null;

  // Compare on the run's ranking metric (falls back to the first numeric one).
  const metricKey = ensembleMetricKey({
    ownMetrics,
    trials: (trialsList.data?.items ?? []) as ResultTrial[],
    task: snapshot?.task as string | undefined,
    planParams: (snapshot?.plan_params as Record<string, unknown> | undefined) ?? null,
  });
  if (!metricKey) return null;
  const lowerBetter = isLowerBetter(metricKey, metricCards.data);

  const ownScore = ownMetrics[metricKey] as number;
  const rows = parents.map((p) => ({
    label: p.model_id,
    value:
      typeof p.metrics[metricKey] === 'number'
        ? (p.metrics[metricKey] as number)
        : 0,
  }));
  rows.push({
    label: kind === 'blended' ? t('ensembles.blend') : t('ensembles.stack'),
    value: ownScore,
  });

  // Highlight the ensemble row + flag whether it beat the best base.
  const bestBase = parents.reduce<number>(
    (acc, p) => {
      const v = p.metrics[metricKey];
      if (typeof v !== 'number') return acc;
      return lowerBetter ? Math.min(acc, v) : Math.max(acc, v);
    },
    lowerBetter ? Number.POSITIVE_INFINITY : Number.NEGATIVE_INFINITY,
  );
  const winning = lowerBetter ? ownScore <= bestBase : ownScore >= bestBase;
  const delta = Math.abs(ownScore - bestBase);

  const chartData: Plotly.Data[] = [
    {
      type: 'bar',
      orientation: 'h',
      x: rows.map((r) => r.value),
      y: rows.map((r) => r.label),
      marker: {
        color: rows.map((_, i) =>
          i === rows.length - 1
            ? PLOT_COLORS.highlight
            : PLOT_COLORS.base,
        ),
      },
      text: rows.map((r) => formatFixed(r.value, 4)),
      textposition: 'outside',
      cliponaxis: false,
      hovertemplate: '%{y}<br>%{x:.4f}<extra></extra>',
    },
  ];
  const chartLayout: Partial<Plotly.Layout> = {
    height: Math.max(220, rows.length * 36 + 60),
    margin: { l: 8, r: 60, t: 12, b: 36 },
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    font: {
      family: plot.fontFamily,
      size: 12,
      color: plot.fontColor,
    },
    xaxis: {
      title: { text: metricKey, standoff: 6 },
      gridcolor: plot.gridColor,
      zerolinecolor: plot.gridColor,
      tickformat: '.3f',
      automargin: true,
      range: (() => {
        const v = rows.map((r) => r.value);
        const min = Math.min(...v, 0);
        const max = Math.max(...v, 1);
        const span = max - min || Math.abs(max) || 1;
        return [min - span * 0.02, max + span * 0.12];
      })(),
    },
    yaxis: { autorange: 'reversed', automargin: true },
    bargap: 0.35,
    showlegend: false,
  };

  return (
    <section>
      <div className="flex items-baseline justify-between mb-3 gap-3 flex-wrap">
        <h2 className="h-section">
          {kind === 'blended' ? t('trialDetail.blendContribution') : t('trialDetail.stackContribution')}
        </h2>
        <span
          className={
            winning
              ? 'pill-success text-[10px] uppercase tracking-wide'
              : 'pill-warn text-[10px] uppercase tracking-wide'
          }
        >
          {winning
            ? t('trialDetail.beatBest', { delta: formatFixed(delta, 4) })
            : t('trialDetail.trailsBest', { delta: formatFixed(delta, 4) })}
        </span>
      </div>
      <div className="card p-3">
        <ChartTextAlternative
          data={chartData}
          layout={chartLayout}
          title={kind === 'blended' ? t('trialDetail.blendContribution') : t('trialDetail.stackContribution')}
          labelHeader={t('plot.colModel')}
          valueHeader={metricKey}
        >
          <Plot
            data={chartData}
            layout={chartLayout}
            config={{ displayModeBar: false, responsive: true }}
            style={{ width: '100%' }}
            useResizeHandler
          />
        </ChartTextAlternative>
        <p className="mt-2 text-[11.5px] text-ink-500 dark:text-ink-400">
          {lowerBetter ? t('trialDetail.lowerIsBetter') : t('trialDetail.higherIsBetter')}
        </p>
      </div>
    </section>
  );
}

// ─── Trial kind chip + lineage ───────────────────────────────────

const TRIAL_KIND_CHIP: Record<string, string> = {
  compare: 'pill-neutral',
  tuned: 'pill-accent',
  ensembled:
    'pill bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300',
  blended:
    'pill bg-cyan-50 text-cyan-700 dark:bg-cyan-500/15 dark:text-cyan-300',
  stacked:
    'pill bg-fuchsia-50 text-fuchsia-700 dark:bg-fuchsia-500/15 dark:text-fuchsia-300',
  manual: 'pill-neutral',
  calibrated: 'pill-accent',
};

function ParentLineage({
  runId,
  parentTrialIds,
  kind,
}: {
  runId: string;
  parentTrialIds: string[];
  kind: string | undefined;
}) {
  const links = useRunLinks();
  const { t } = useTranslation('runs');
  // Resolve each parent's display name lazily. The trials list is already
  // cached on the run page so this is usually a cache hit.
  const trialsList = useQuery({
    queryKey: ['runs', runId, 'trials'],
    queryFn: () => runsApi.trials(runId),
    enabled: !!runId,
    staleTime: 30_000,
  });
  const byId = useMemo(() => {
    const m: Record<string, { id: string; model_id: string }> = {};
    for (const item of trialsList.data?.items ?? []) m[item.id] = item;
    return m;
  }, [trialsList.data]);

  const verb =
    kind === 'tuned'
      ? t('trialDetail.from.tuned')
      : kind === 'ensembled'
        ? t('trialDetail.from.ensembled')
        : kind === 'calibrated'
          ? t('trialDetail.from.calibrated')
        : kind === 'blended'
          ? t('trialDetail.from.blended')
          : kind === 'stacked'
            ? t('trialDetail.from.stacked')
            : t('trialDetail.from.derived');
  return (
    <p className="mt-2 text-xs text-ink-500 dark:text-ink-400 flex flex-wrap items-center gap-1.5">
      <span>{verb}</span>
      {parentTrialIds.map((pid, i) => {
        const p = byId[pid];
        const label = p?.model_id ?? pid.slice(0, 8);
        return (
          <span key={pid} className="inline-flex items-center gap-1">
            <Link
              to={links.model(runId, pid)}
              className="px-1.5 py-0.5 rounded bg-ink-100 dark:bg-ink-800 font-mono text-[11px] text-ink-700 dark:text-ink-300 hover:text-accent-600 hover:underline"
            >
              {label}
            </Link>
            {i < parentTrialIds.length - 1 && (
              <span className="text-ink-300">·</span>
            )}
          </span>
        );
      })}
    </p>
  );
}
