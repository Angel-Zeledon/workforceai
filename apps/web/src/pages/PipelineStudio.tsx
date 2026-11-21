/**
 * /workspaces/:wsId/projects/:projectId/pipeline-studio/:specId — the
 * visual drag & drop editor itself.
 *
 * Loads everything the canvas + side panels need, holds the in-progress
 * edit as local state (`steps` / `modelSelection`), and wires up the
 * three actions from the sub-project brief:
 *
 *   - Save — PATCH's the current version, which creates the *next*
 *     version and navigates to it (versioning never mutates in place).
 *   - Validate — always operates on a persisted version, so it saves
 *     first if there are unsaved local edits, then calls `/validate`
 *     and surfaces per-block errors + the remaining-columns count.
 *   - Execute — same "save first if dirty" rule, then dispatches a Run
 *     and keeps the user on the canvas: the model-selection block picks
 *     the run up and reports it (and every trial under it) live via
 *     `<PipelineStudioRunStatus>`, which still links out to the full
 *     `/runs/:runId` page for the event log, leaderboard and promote
 *     actions. Nothing is fabricated — every status shown is a real
 *     `Run.status` / `Trial.status` read back from the API.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  describeApi,
  experimentsApi,
  pipelineSpecsApi,
  pipelineStepsApi,
  dataSourcesApi,
  runsApi,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { BackButton } from '@/components/BackButton';
import { StepCatalogPanel } from '@/components/StepCatalogPanel';
import { PipelineStudioCanvas } from '@/components/PipelineStudioCanvas';
import { StepConfigPanel } from '@/components/StepConfigPanel';
import { AlgorithmsStep } from '@/components/AlgorithmsStep';
import { likelyDateColumns } from '@/components/ForecastSettings.helpers';
import { groupColumnCandidates } from '@/components/ValidationSettings.helpers';
import { TrainingOverlay } from '@/components/TrainingOverlay';
import { TrainingChip } from '@/components/TrainingChip';
import { RecommendationsPanel } from '@/components/RecommendationsPanel';
import { PipelineAssistantPanel } from '@/components/PipelineAssistantPanel';
import { PipelineStudioRunStatus } from '@/components/PipelineStudioRunStatus';
import {
  addStep,
  duplicateStep,
  moveStep,
  removeStep,
  toggleEnabled,
  updateStepColumns,
  updateStepParams,
} from '@/components/PipelineStudio.helpers';
import type {
  ModelSelection,
  PipelineSpecStep,
  PipelineSpecValidateResponse,
  StepCard,
} from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Dialog } from '@/components/Dialog';
import { CommentsPanel } from '@/components/CommentsPanel';
import { MessageSquare } from 'lucide-react';

function normalizeModelSelection(sel: ModelSelection | undefined): ModelSelection {
  return { mode: 'single', ...(sel ?? {}) };
}

export function PipelineStudio() {
  const { wsId = '', projectId = '', specId = '' } = useParams<{
    wsId: string;
    projectId: string;
    specId: string;
  }>();
  const { t } = useTranslation('studio');
  const nav = useNavigate();
  const qc = useQueryClient();

  const spec = useQuery({
    queryKey: ['pipeline-specs', specId],
    queryFn: () => pipelineSpecsApi.get(specId),
    enabled: !!specId,
  });
  const experiment = useQuery({
    queryKey: ['experiments', projectId, spec.data?.experiment_id],
    queryFn: () => experimentsApi.get(projectId, spec.data!.experiment_id),
    enabled: !!projectId && !!spec.data,
  });
  // The backing `DataSource` comes straight off the spec — the server
  // resolves `dataset_id` → `DataSource.id` for us.
  const dataSourceId = spec.data?.data_source_id ?? null;
  const profile = useQuery({
    queryKey: ['data-sources', dataSourceId, 'profile'],
    queryFn: () => dataSourcesApi.profile(dataSourceId!),
    enabled: !!dataSourceId,
  });
  const catalog = useQuery({
    queryKey: ['pipeline-steps-catalog'],
    queryFn: () => pipelineStepsApi.catalog(),
    staleTime: 10 * 60 * 1000,
  });
  const models = useQuery({
    queryKey: ['describe', 'models', experiment.data?.task],
    queryFn: () => describeApi.models(experiment.data!.task),
    enabled: !!experiment.data?.task,
  });
  const metrics = useQuery({
    queryKey: ['describe', 'metrics', experiment.data?.task],
    queryFn: () => describeApi.metrics(experiment.data!.task),
    enabled: !!experiment.data?.task,
  });
  const versions = useQuery({
    queryKey: ['pipeline-specs', 'versions', spec.data?.family_id],
    queryFn: () => pipelineSpecsApi.versions(spec.data!.family_id),
    enabled: !!spec.data?.family_id,
  });
  const runs = useQuery({
    queryKey: ['runs', 'for-experiment', spec.data?.experiment_id],
    queryFn: () => runsApi.listForExperiment(spec.data!.experiment_id),
    enabled: !!spec.data?.experiment_id,
  });

  const catalogById = useMemo(
    () => new Map<string, StepCard>((catalog.data ?? []).map((c) => [c.id, c])),
    [catalog.data],
  );

  // ── Local edit state — re-synced whenever a *different* spec version
  //    loads (initial open, or navigating between versions), but left
  //    alone on background refetches of the same version so in-progress
  //    edits are never clobbered.
  const [steps, setSteps] = useState<PipelineSpecStep[]>([]);
  const [modelSelection, setModelSelection] = useState<ModelSelection>({ mode: 'single' });
  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null);
  const [validation, setValidation] = useState<PipelineSpecValidateResponse | null>(null);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [loadedForSpecId, setLoadedForSpecId] = useState<string | null>(null);
  /** The Run this session's Execute dispatched. Watched live on the
   *  model-selection block instead of navigating away. */
  const [executedRunId, setExecutedRunId] = useState<string | null>(null);
  const [trainingRunId, setTrainingRunId] = useState<string | null>(null);
  const [backgroundRunId, setBackgroundRunId] = useState<string | null>(null);
  /** Pipeline family the run state above belongs to. Saving or training
   *  moves to a new version of the same family (keep the run state); opening
   *  a different pipeline in the same mounted page must drop it. */
  const runStateFamilyId = useRef<string | null>(null);

  useEffect(() => {
    if (spec.data && loadedForSpecId !== spec.data.id) {
      if (
        runStateFamilyId.current !== null &&
        runStateFamilyId.current !== spec.data.family_id
      ) {
        setExecutedRunId(null);
        setTrainingRunId(null);
        setBackgroundRunId(null);
      }
      runStateFamilyId.current = spec.data.family_id;
      setSteps(spec.data.steps);
      setModelSelection(normalizeModelSelection(spec.data.model_selection));
      setSelectedBlockId(null);
      setValidation(null);
      setLoadedForSpecId(spec.data.id);
    }
  }, [spec.data, loadedForSpecId]);

  const dirty = useMemo(() => {
    if (!spec.data || loadedForSpecId !== spec.data.id) return false;
    return (
      JSON.stringify(steps) !== JSON.stringify(spec.data.steps) ||
      JSON.stringify(modelSelection) !==
        JSON.stringify(normalizeModelSelection(spec.data.model_selection))
    );
  }, [steps, modelSelection, spec.data, loadedForSpecId]);

  const target = experiment.data?.target ?? null;
  // Time series: the target (the series itself) stays pickable, because
  // invertible transforms may act on it; every other column is exogenous.
  const isForecast = experiment.data?.task === 'time_series';
  // An explicitly chosen date column is the series' index, never a step input.
  const dateColumn = isForecast ? (modelSelection.forecast?.date_column ?? null) : null;
  const datasetColumns = useMemo(
    () =>
      (profile.data?.columns ?? []).filter(
        (c) => (isForecast || c.name !== target) && c.name !== dateColumn,
      ),
    [profile.data, target, isForecast, dateColumn],
  );
  /** Step types offered in the catalogue: forecasting only gets the ones
   *  valid for the target series or the exogenous columns. */
  const stepCatalog = useMemo(
    () =>
      isForecast
        ? (catalog.data ?? []).filter((c) => (c.time_series_scopes ?? []).length > 0)
        : (catalog.data ?? []),
    [catalog.data, isForecast],
  );

  // ── Block operations ──────────────────────────────────────────────

  function handleAddStep(card: StepCard, atIndex?: number) {
    const { steps: next, newStepId } = addStep(steps, card, atIndex);
    setSteps(next);
    setSelectedBlockId(newStepId);
  }

  function handleDropNewStep(stepTypeId: string, atIndex: number) {
    const card = catalogById.get(stepTypeId);
    if (card) handleAddStep(card, atIndex);
  }

  function handleReorder(fromIndex: number, toIndex: number) {
    setSteps((prev) => moveStep(prev, fromIndex, toIndex));
  }

  function handleDuplicate(stepId: string) {
    const { steps: next, newStepId } = duplicateStep(steps, stepId);
    setSteps(next);
    if (newStepId) setSelectedBlockId(newStepId);
  }

  function handleDelete(stepId: string) {
    setSteps((prev) => removeStep(prev, stepId));
    setSelectedBlockId((prev) => (prev === stepId ? null : prev));
  }

  function handleToggleEnabled(stepId: string) {
    setSteps((prev) => toggleEnabled(prev, stepId));
  }

  function handleChangeParams(params: Record<string, unknown>) {
    if (!selectedBlockId || selectedBlockId === 'model') return;
    setSteps((prev) => updateStepParams(prev, selectedBlockId, params));
  }

  function handleChangeColumns(columns: string[]) {
    if (!selectedBlockId || selectedBlockId === 'model') return;
    setSteps((prev) => updateStepColumns(prev, selectedBlockId, columns));
  }

  // ── Recommendations ───────────────────────────────────────────────
  //
  // Accepting copies the engine's step dict into `steps_json` unchanged, so
  // no new endpoint is needed: both handlers append `step` as-is.

  /** Append and persist in one action. */
  function handleAcceptRecommendation(step: PipelineSpecStep) {
    if (steps.some((s) => s.id === step.id)) return;
    const next = [...steps, step];
    setSteps(next);
    save.mutate({ steps: next });
  }

  /** Append without persisting and select the block, so the step config
   *  panel opens on it and the column scope can be adjusted before Save. */
  function handleEditRecommendationColumns(step: PipelineSpecStep) {
    if (steps.some((s) => s.id === step.id)) {
      setSelectedBlockId(step.id);
      return;
    }
    setSteps((prev) => [...prev, step]);
    setSelectedBlockId(step.id);
  }

  // ── LLM pipeline assistant ───────────────────────────────────────
  //
  // Accepting only replaces the local edit state; the user still Saves (new
  // version) and Executes. The LLM never persists or runs anything.

  function handleApplySuggestion(next: { steps: PipelineSpecStep[]; modelSelection: ModelSelection }) {
    setSteps(next.steps);
    setModelSelection(next.modelSelection);
    setSelectedBlockId(null);
    setValidation(null);
  }

  // ── Save / Validate / Execute ────────────────────────────────────

  /** `steps` is passed in so a caller that has just computed the next array
   *  (accepting a recommendation) persists it in the same tick. */
  const save = useMutation({
    mutationFn: (vars: { steps: PipelineSpecStep[] }) =>
      pipelineSpecsApi.update(specId, {
        name: spec.data?.name,
        steps: vars.steps,
        model_selection: modelSelection,
      }),
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: ['pipeline-specs'] });
      nav(`/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${updated.id}`, {
        replace: true,
      });
    },
  });

  /** Every Validate/Execute call must act on a *persisted* version — save
   *  first if there are local edits, otherwise reuse the current id. */
  async function ensureSaved(): Promise<{ id: string }> {
    if (!dirty) return { id: specId };
    const updated = await save.mutateAsync({ steps });
    return { id: updated.id };
  }

  const validateAction = useMutation({
    mutationFn: async () => {
      const { id } = await ensureSaved();
      const available_columns: Record<string, string> = {};
      for (const col of datasetColumns) available_columns[col.name] = col.kind;
      return pipelineSpecsApi.validate(id, available_columns);
    },
    onSuccess: setValidation,
  });

  const executeAction = useMutation({
    mutationFn: async () => {
      const { id } = await ensureSaved();
      if (!dataSourceId) {
        throw new Error(t('editor.noDataSourceError'));
      }
      return pipelineSpecsApi.execute(id, { data_source_id: dataSourceId });
    },
    onSuccess: (run) => {
      // Stay on the canvas — the model-selection block takes it from
      // here. The run list below refreshes so the new run appears there
      // too, and `<PipelineStudioRunStatus>` keeps the deep link out to
      // /runs/:id available.
      setExecutedRunId(run.id);
      qc.invalidateQueries({ queryKey: ['runs', 'for-experiment'] });
    },
  });

  /** Hook point for the training loading screen (a later task): called with
   *  the id of the run "Train" just started. */
  function onTrainStarted(runId: string) {
    setExecutedRunId(runId);
    setTrainingRunId(runId);
    setBackgroundRunId(null);
    qc.invalidateQueries({ queryKey: ['runs', 'for-experiment'] });
  }

  const trainAction = useMutation({
    mutationFn: async (selection: ModelSelection) => {
      if (!dataSourceId) {
        throw new Error(t('editor.noDataSourceError'));
      }
      const updated = await pipelineSpecsApi.update(specId, {
        name: spec.data?.name,
        steps,
        model_selection: selection,
      });
      // The new version exists now: move to it right away so a retry after a
      // failed execute does not fork another version from the old one.
      qc.invalidateQueries({ queryKey: ['pipeline-specs'] });
      nav(`/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${updated.id}`, {
        replace: true,
      });
      const run = await pipelineSpecsApi.execute(updated.id, { data_source_id: dataSourceId });
      return { updated, run };
    },
    onSuccess: ({ run }) => {
      onTrainStarted(run.id);
      setSelectedBlockId(null);
    },
  });

  /** Prefer the run this session launched; otherwise adopt whichever run
   *  of this pipeline's experiment is still in flight, so reopening the
   *  Studio mid-run still shows live status instead of a dead block. */
  const watchedRunId =
    executedRunId ??
    (runs.data ?? []).find((r) => r.status === 'queued' || r.status === 'running')?.id ??
    null;

  const latestRunId =
    watchedRunId ??
    [...(runs.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at))[0]?.id ??
    null;

  const canExecute =
    (modelSelection.models?.length ?? 0) > 0 ||
    (modelSelection.mode === 'compare'
      ? (modelSelection.include?.length ?? 0) > 0
      : !!modelSelection.model_id);

  const errorsByStepId = useMemo(() => {
    const m: Record<string, string> = {};
    for (const e of validation?.errors ?? []) m[e.step_id] = e.message;
    return m;
  }, [validation]);

  const modelSelectionSummary = useMemo(
    () => summarizeModelSelection(modelSelection, models.data ?? [], t),
    [modelSelection, models.data, t],
  );

  const selectedStep = steps.find((s) => s.id === selectedBlockId);
  const selectedStepId = selectedStep?.id ?? null;

  // Config drawer a11y: Escape closes it; focus moves in on open (when it is a
  // drawer, i.e. below xl) and returns to the previously focused element on close.
  const configRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!selectedStepId) return;
    const box = configRef.current;
    const drawer =
      typeof window.matchMedia === 'function'
        ? window.matchMedia('(max-width: 1279px)').matches
        : true;
    if (drawer) {
      returnFocusRef.current = document.activeElement as HTMLElement | null;
      box?.focus();
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      // Only when focus is in the drawer or nowhere in particular (body);
      // another dialog / control owns Escape otherwise.
      const node = e.target as Node | null;
      if (node === document.body || node === document.documentElement || box?.contains(node)) {
        setSelectedBlockId(null);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      const back = returnFocusRef.current;
      returnFocusRef.current = null;
      const active = document.activeElement;
      const focusLost = !active || active === document.body || !!box?.contains(active);
      if (focusLost && back && document.contains(back)) back.focus();
    };
  }, [selectedStepId]);

  if (spec.isLoading) {
    return <p className="text-sm text-ink-500 dark:text-ink-400">{t('editor.loading')}</p>;
  }
  if (spec.error || !spec.data) {
    return <p className="error">{errorMessage(spec.error) || t('editor.notFound')}</p>;
  }

  return (
    // Workspace layout: at lg+ the page fits the viewport and panels scroll inside.
    <div className="flex flex-col gap-3 lg:h-[calc(100vh-8.5rem)]">
      <header className="space-y-2 shrink-0">
        <PageHeader
          title={spec.data.name}
          subtitle={
            <span className="inline-flex flex-wrap items-center gap-2 align-middle">
              {versions.data && versions.data.length > 1 ? (
                <select
                  aria-label={t('editor.versionAria')}
                  className="input text-xs w-auto"
                  value={spec.data.id}
                  onChange={(e) => {
                    nav(`/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${e.target.value}`);
                  }}
                >
                  {versions.data.map((v) => (
                    <option key={v.id} value={v.id}>
                      {t('list.version', { version: v.version })}
                    </option>
                  ))}
                </select>
              ) : (
                <span className="pill-accent text-[10px] uppercase tracking-wide">
                  {t('list.version', { version: spec.data.version })}
                </span>
              )}
              {dirty && (
                <span className="pill-neutral text-[10px] uppercase tracking-wide">
                  {t('editor.unsaved')}
                </span>
              )}
            </span>
          }
          breadcrumb={
            <>
              <BackButton />
              <nav className="text-xs text-ink-500 dark:text-ink-400">
          <Link
            to={`/workspaces/${wsId}/projects/${projectId}/pipeline-studio`}
            className="hover:text-ink-900 dark:hover:text-ink-50"
          >
            {t('list.title')}
          </Link>
          <span className="mx-1.5 text-ink-300 dark:text-ink-700">/</span>
          <span className="text-ink-700 dark:text-ink-300">{spec.data.name}</span>
        </nav>
            </>
          }
          actions={
            <>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setCommentsOpen(true)}
              title={t('editor.commentsHint')}
            >
              <MessageSquare className="h-4 w-4" aria-hidden />
              {t('editor.comments')}
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={!dirty || save.isPending}
              onClick={() => save.mutate({ steps })}
            >
              {save.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={validateAction.isPending}
              onClick={() => validateAction.mutate()}
            >
              {validateAction.isPending ? t('editor.validating') : t('editor.validate')}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={!canExecute || executeAction.isPending}
              onClick={() => executeAction.mutate()}
              title={!canExecute ? t('editor.pickAlgorithmFirst') : undefined}
            >
              {executeAction.isPending ? t('editor.starting') : t('editor.execute')}
            </button>
            </>
          }
        />
        {backgroundRunId && (
          <TrainingChip runId={backgroundRunId} onDismiss={() => setBackgroundRunId(null)} />
        )}
        {save.error && <p className="error">{errorMessage(save.error)}</p>}
        {validateAction.error && <p className="error">{errorMessage(validateAction.error)}</p>}
        {executeAction.error && <p className="error">{errorMessage(executeAction.error)}</p>}
        {trainAction.error && selectedBlockId !== 'model' && (
          <p className="error">{errorMessage(trainAction.error)}</p>
        )}
        {!dataSourceId && (
          <p className="error">
            {t('editor.noDataSource')}
          </p>
        )}
        {validation && (
          <p
            className={`text-xs px-3 py-1.5 rounded-md inline-block ${
              validation.valid
                ? 'bg-success-50 text-success-600 dark:bg-success-500/15 dark:text-success-500'
                : 'bg-danger-50 text-danger-600 dark:bg-danger-500/15 dark:text-danger-500'
            }`}
          >
            {validation.valid
              ? t('editor.valid', { count: validation.remaining_columns.length })
              : t('editor.invalid', { count: validation.errors.length })}
          </p>
        )}
      </header>

      {trainingRunId ? (
        <TrainingOverlay
          runId={trainingRunId}
          onBackground={() => {
            setBackgroundRunId(trainingRunId);
            setTrainingRunId(null);
          }}
          onBackToAlgorithms={() => {
            setTrainingRunId(null);
            setExecutedRunId(null);
            setSelectedBlockId('model');
          }}
        />
      ) : selectedBlockId === 'model' && experiment.data ? (
        <AlgorithmsStep
          key={spec.data.id}
          task={experiment.data.task}
          models={models.data ?? []}
          modelSelection={modelSelection}
          onTrain={(selection) => trainAction.mutate(selection)}
          onCancel={() => {
            trainAction.reset();
            setSelectedBlockId(null);
          }}
          training={trainAction.isPending}
          trainError={trainAction.error}
          resultsHref={latestRunId ? `/runs/${latestRunId}/results` : null}
          datasetRows={profile.data?.shape.rows ?? null}
          dateColumns={(profile.data?.columns ?? [])
            .map((c) => c.name)
            .filter((n) => n !== target)}
          dateCandidates={likelyDateColumns(profile.data?.columns ?? [], target)}
          groupColumns={groupColumnCandidates(
            (profile.data?.columns ?? []).map((c) => c.name),
            target,
            steps,
          )}
        />
      ) : (
      <div className="grid grid-cols-1 lg:grid-cols-[260px_1fr] xl:grid-cols-[260px_1fr_340px] gap-4 lg:flex-1 lg:min-h-0 lg:grid-rows-[minmax(0,1fr)]">
        <StepCatalogPanel
          className="max-h-[50vh] lg:max-h-none lg:h-full"
          catalog={stepCatalog}
          onAddStep={(card) => handleAddStep(card)}
          disabled={save.isPending}
        />

        <div className="lg:h-full lg:overflow-y-auto lg:pr-1">
        {/* The LLM assistant only knows tabular pipelines. */}
        {!isForecast && (
        <PipelineAssistantPanel
          className="mb-3"
          workspaceId={wsId}
          pipelineSpecId={spec.data.id}
          steps={steps}
          modelSelection={modelSelection}
          catalogById={catalogById}
          models={models.data ?? []}
          onApply={handleApplySuggestion}
          disabled={save.isPending}
        />
        )}
        <RecommendationsPanel
          className="mb-3"
          dataSourceId={dataSourceId}
          pipelineSpecId={spec.data.id}
          targetColumn={target}
          catalogById={catalogById}
          onAccept={handleAcceptRecommendation}
          onEditColumns={handleEditRecommendationColumns}
          appliedStepIds={steps.map((s) => s.id)}
          disabled={save.isPending}
          allowStepType={
            isForecast
              ? (type) => (catalogById.get(type)?.time_series_scopes ?? []).includes('exogenous')
              : undefined
          }
        />
        {isForecast && target && (
          <p
            data-testid="forecast-steps-note"
            className="mb-3 rounded-lg border border-accent-200 bg-accent-50/60 px-3 py-2 text-[12.5px] text-ink-700 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-200"
          >
            <Trans
              t={t}
              i18nKey="editor.forecastStepsNote"
              values={{ target }}
              components={{ mono: <span className="font-mono" /> }}
            />
          </p>
        )}
        <div className="sticky top-0 z-10 bg-canvas dark:bg-ink-950 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
          <Trans
            t={t}
            i18nKey="editor.pipelineHeading"
            count={steps.length}
            components={{ muted: <span className="font-normal text-ink-500 dark:text-ink-400" /> }}
          />
        </div>
        <PipelineStudioCanvas
          steps={steps}
          catalogById={catalogById}
          dataset={
            profile.data
              ? { name: profile.data.name ?? t('canvas.datasetLabel'), rows: profile.data.shape.rows, cols: profile.data.shape.cols }
              : null
          }
          modelSelectionSummary={modelSelectionSummary}
          selectedBlockId={selectedBlockId}
          errorsByStepId={errorsByStepId}
          onSelectBlock={setSelectedBlockId}
          onReorder={handleReorder}
          onDuplicate={handleDuplicate}
          onDelete={handleDelete}
          onToggleEnabled={handleToggleEnabled}
          onDropNewStep={handleDropNewStep}
          modelStatusSlot={
            watchedRunId ? <PipelineStudioRunStatus runId={watchedRunId} /> : undefined
          }
        />
        </div>

        {/* Below xl the config panel is a right-side drawer over the canvas
            (own scroll); at xl it is the third grid column. */}
        <div
          ref={configRef}
          data-testid="step-config-container"
          tabIndex={-1}
          {...(selectedStep
            ? { role: 'complementary', 'aria-label': t('editor.stepConfigAria') }
            : {})}
          className={
            selectedStep
              ? 'max-xl:fixed max-xl:inset-y-0 max-xl:right-0 max-xl:z-40 max-xl:w-[360px] max-xl:max-w-full max-xl:bg-canvas max-xl:p-3 max-xl:shadow-soft-3 dark:max-xl:bg-ink-950 xl:h-full xl:min-h-0 focus:outline-none'
              : 'xl:h-full xl:min-h-0'
          }
        >
          {selectedStep ? (
            <StepConfigPanel
              step={selectedStep}
              card={catalogById.get(selectedStep.type)}
              datasetColumns={datasetColumns}
              modelIds={(models.data ?? []).map((m) => m.id)}
              metricIds={(metrics.data ?? []).map((m) => m.id)}
              onChangeParams={handleChangeParams}
              onChangeColumns={handleChangeColumns}
              onClose={() => setSelectedBlockId(null)}
            />
          ) : (
            <div className="hidden xl:block rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-6 text-center text-xs text-ink-500 dark:text-ink-400">
              {t('editor.selectBlockHint')}
            </div>
          )}
        </div>
      </div>
      )}

      <Dialog
        open={commentsOpen}
        onClose={() => setCommentsOpen(false)}
        title={t('editor.comments')}
        description={t('editor.commentsBody')}
        size="md"
      >
        <CommentsPanel target="pipeline_spec" targetId={spec.data.id} projectId={projectId} />
      </Dialog>

      {/* ────────── Runs launched from this pipeline (any version) */}
      <details className="shrink-0">
        <summary className="cursor-pointer select-none h-section">
          {t('editor.runsHeading')}{' '}
          <span className="text-ink-500 dark:text-ink-400 font-normal">({runs.data?.length ?? 0})</span>
        </summary>
        {(runs.data?.length ?? 0) === 0 ? (
          <p className="mt-2 text-sm text-ink-500 dark:text-ink-400">
            {t('editor.noRuns')}
          </p>
        ) : (
          <ul className="mt-2 max-h-40 overflow-y-auto rounded-xl bg-white dark:bg-ink-900 border border-ink-200 dark:border-ink-800 shadow-soft-1 divide-y divide-ink-100 dark:divide-ink-800">
            {runs.data!.map((r) => (
              <li key={r.id}>
                <Link
                  to={`/runs/${r.id}`}
                  className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-ink-50 dark:hover:bg-ink-950/40 transition-colors"
                >
                  <span className="text-sm font-mono text-ink-700 dark:text-ink-300">
                    {r.id.slice(0, 8)}
                  </span>
                  <span className="pill-neutral capitalize text-[10px]">
                    {t(`runStatus.status.${r.status}`)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </details>
    </div>
  );
}

function summarizeModelSelection(
  sel: ModelSelection,
  models: { id: string; name: string }[],
  t: TFunction<'studio'>,
): string {
  if (sel.models && sel.models.length > 0) {
    const n = sel.models.length;
    return n === 1
      ? (models.find((m) => m.id === sel.models![0]!.id)?.name ?? sel.models[0]!.id)
      : t('editor.compareAlgorithms', { count: n });
  }
  if (sel.mode === 'compare') {
    const n = sel.include?.length ?? 0;
    return n > 0 ? t('editor.compareAlgorithms', { count: n }) : t('editor.compareNone');
  }
  if (sel.model_id) {
    return models.find((m) => m.id === sel.model_id)?.name ?? sel.model_id;
  }
  return t('editor.pickAlgorithm');
}
