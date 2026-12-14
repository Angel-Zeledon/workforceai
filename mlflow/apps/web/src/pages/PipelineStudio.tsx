/**
 * /workspaces/:wsId/projects/:projectId/pipeline-studio/:specId — the
 * pipeline, whole: one page with six steps, always one click apart.
 *
 *   - Data: the dataset it uses and what it predicts.
 *   - Columns: what happens to each dataset column (`ColumnBoard`).
 *   - Models: which algorithms to try and how they are validated.
 *   - Train: a summary, a check, training and how each run was trained.
 *   - Results: the models of its runs, compared, opened and downloaded.
 *   - Deploy: its endpoints, and the form to deploy any of its models.
 *
 * The step (`?step=`), the open transformation (`?op=`) and what Train,
 * Results and Deploy show (`run`, `tab`, `model`...) live in the URL, so Back
 * works; they are remembered per person and pipeline, so opening it again
 * returns there. Nothing here leads to the history pages (Data, Runs,
 * Deployments) except links that say so. Edits are held here and nothing is lost when moving
 * around; they reach the server on "Save version" (PATCH creates the *next*
 * version, versions are never mutated), or before a check / run, which always
 * act on a saved version. Nothing is fabricated: every status shown is a real
 * `Run.status` / `Trial.status` read back from the API.
 */

import { Suspense, lazy, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { Copy, GitCompare, MessageSquare, RotateCcw, Save } from 'lucide-react';
import {
  Link,
  useLocation,
  useNavigate,
  useNavigationType,
  useParams,
  useSearchParams,
} from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { validationErrorText } from '@/api/errors';
import {
  dataSourcesApi,
  describeApi,
  experimentsApi,
  pipelineSpecsApi,
  pipelineStepsApi,
  runsApi,
} from '@/api/endpoints';
import { dataPrepApi } from '@/api/dataprep';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import type {
  ModelSelection,
  PipelineSpecRead,
  PipelineSpecStep,
  PipelineSpecValidateResponse,
  PipelineStepPreviewResponse,
  StepCard,
} from '@/api/types';
import { AcrossColumns } from '@/components/AcrossColumns';
import { AlgorithmsStep } from '@/components/AlgorithmsStep';
import { RunEstimateCard } from '@/components/estimate/RunEstimateCard';
import { entriesFromSelection, parseTrainError, trainBlocker } from '@/components/AlgorithmsStep.helpers';
import { ColumnBoard } from '@/components/ColumnBoard';
import { RecipeSwitcher } from '@/components/RecipeSwitcher';
import {
  addVariant,
  deleteVariant,
  recipesAvailable,
  renameVariant,
  setVariantSteps,
  variantUses,
  variantsOf,
  withVariants,
} from '@/components/recipes.helpers';
import {
  applyOperation,
  columnSuggestions,
  boardRows,
  isAcrossColumns,
  newColumnsKey,
  replaceStep,
  stepProblems,
} from '@/components/columnBoard.helpers';
import { CommentsPanel } from '@/components/CommentsPanel';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { DatasetStrip } from '@/components/DatasetStrip';
import { Dialog } from '@/components/Dialog';
import { OtherDraftBanner, OtherTabBanner, RestoredDraftBanner } from '@/components/DraftBanner';
import { likelyDateColumns } from '@/components/ForecastSettings.helpers';
import { AutoFeaturePanel } from '@/components/AutoFeaturePanel';
import { appendKept, supportsAutoFe } from '@/components/AutoFeaturePanel.helpers';
import { PipelineAssistantPanel } from '@/components/PipelineAssistantPanel';
import {
  duplicateStep,
  moveStep,
  newStepId,
  removeStep,
  toggleEnabled,
} from '@/components/PipelineStudio.helpers';
import type { DoctorFix } from '@/api/doctor';
import { DataDoctor } from '@/components/doctor/DataDoctor';
import { useDoctor } from '@/components/doctor/useDoctor';
import { openCounts } from '@/components/doctor/doctorState';
import { applyFix, isFixApplied } from '@/components/preflight/preflightFixes';
import { PreflightPanel } from '@/components/preflight/PreflightPanel';
import { PipelineDataStage } from '@/components/PipelineDataStage';
import { PipelineTrainRun } from '@/components/PipelineTrainStage';
import { RecommendationsPanel } from '@/components/RecommendationsPanel';
import { ComputeTargetPicker } from '@/components/ComputeTargetPicker';
import { ReviewStage } from '@/components/ReviewStage';
import { StageList, StageNav, StageTabs } from '@/components/StageBar';
import {
  placeParams,
  readPlace,
  type StageInfo,
  type StageKey,
  type StageState,
} from '@/components/stageBar.helpers';
import { StepEditor } from '@/components/StepEditor';
import { StepList } from '@/components/StepList';
import type { PreviewFn } from '@/components/StepPreview';
import { normalizeParams, type WizardContext } from '@/components/stepWizard.helpers';
import { NoticeToast } from '@/components/NoticeToast';
import { TrainingChip } from '@/components/TrainingChip';
import { StageCoach, type CoachKind } from '@/components/StageCoach';
import { SaveStatus } from '@/components/SaveStatus';
import { SaveVersionDialog } from '@/components/SaveVersionDialog';
import { VersionContext } from '@/components/VersionContext';
import { TrainingOverlay } from '@/components/TrainingOverlay';
import { UndoToast } from '@/components/UndoToast';
import { useOpText } from '@/components/useOpText';
import { useProblemText } from '@/components/useProblemText';
import { useShellTop } from '@/components/useShellTop';
import { groupColumnCandidates } from '@/components/ValidationSettings.helpers';
import { DesktopHint } from '@/components/ui/DesktopHint';
import { PageHeader, type HeaderAction } from '@/components/ui/PageHeader';
import { useLeaveGuard } from '@/hooks/useLeaveGuard';
import { useMediaQuery } from '@/hooks/useMediaQuery';
import { usePipelineDraft, type PipelineDraft } from '@/hooks/usePipelineDraft';
import { usePipelineDeployments } from '@/hooks/usePipelineDeployments';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { rememberPlace, usePlaces } from '@/nav/pipelinePlaces';
import { formatInteger } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { RunLinksContext, pipelineRunLinks } from '@/nav/runLinks';
import { useAuthStore } from '@/state/auth';
import { HelpTip } from '@/components/ui/HelpTip';
import { DuplicateDialog } from '@/components/PipelineManagement';
import { PipelineVersionDiff } from '@/components/PipelineVersionDiff';
import { versionOption } from '@/components/PipelineVersionDiff.helpers';
import { LlmCandidatesPanel } from '@/components/llmvs/LlmCandidatesPanel';

// Their own chunks: the editor opens without waiting for charts and model pages.
const PipelineResultsStage = lazy(() =>
  import('@/components/PipelineResultsStage').then((m) => ({ default: m.PipelineResultsStage })),
);
const PipelineDeployStage = lazy(() =>
  import('@/components/PipelineDeployStage').then((m) => ({ default: m.PipelineDeployStage })),
);

function normalizeModelSelection(sel: ModelSelection | undefined): ModelSelection {
  const next: ModelSelection = { mode: 'single', ...(sel ?? {}) };
  // No variants is the same as the key being absent.
  if (next.recipe_variants && next.recipe_variants.length === 0) delete next.recipe_variants;
  return next;
}

/**
 * Versions replaced by a save in this tab (old id -> new id, per query client). History entries
 * made before the save still point at the old version: going Back to one must
 * land on the newest, or the saved work would look gone. Opening an old
 * version on purpose (version picker, a link) takes it out again.
 */
const supersededByClient = new WeakMap<QueryClient, Map<string, string>>();

function supersededOf(qc: QueryClient): Map<string, string> {
  let map = supersededByClient.get(qc);
  if (!map) supersededByClient.set(qc, (map = new Map()));
  return map;
}

function newestOf(supersededBy: Map<string, string>, id: string): string {
  const seen = new Set<string>();
  let current = id;
  while (supersededBy.has(current) && !seen.has(current)) {
    seen.add(current);
    current = supersededBy.get(current)!;
  }
  return current;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Nothing in the draft that the saved version does not have. */
function draftIsSaved(draft: PipelineDraft, saved: PipelineSpecRead): boolean {
  return (
    Object.keys(draft.open).length === 0 &&
    same(draft.steps, saved.steps) &&
    same(normalizeModelSelection(draft.modelSelection), normalizeModelSelection(saved.model_selection))
  );
}

export function PipelineStudio() {
  const {
    wsId = '',
    projectId = '',
    specId: routeSpecId = '',
  } = useParams<{
    wsId: string;
    projectId: string;
    specId: string;
  }>();
  const { t } = useTranslation('studio');
  const { t: tExperiments } = useTranslation('experiments');
  const { t: tAutoml } = useTranslation('automl');
  const { t: tData } = useTranslation('data');
  const nav = useNavigate();
  const { search } = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  // Links to runs, models and deployments stay in this page.
  const runLinks = useMemo(() => pipelineRunLinks(searchParams), [searchParams]);
  const qc = useQueryClient();
  const navigationType = useNavigationType();
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const isDemoUser = useAuthStore((s) => s.user?.is_demo === true);
  const supersededBy = supersededOf(qc);
  // Resolved while rendering, so an outdated version is never loaded.
  const specId = navigationType === 'PUSH' ? routeSpecId : newestOf(supersededBy, routeSpecId);
  useEffect(() => {
    if (navigationType === 'PUSH') supersededBy.delete(routeSpecId);
  }, [navigationType, routeSpecId, supersededBy]);
  const editorPath = (id: string) =>
    `/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${id}`;
  const wide = useMediaQuery('(min-width: 1280px)', true);
  // A known viewer gets a read-only editor; while the role is unknown (or
  // could not be read) the API still refuses what is not allowed.
  const readOnly = useProjectAccess(projectId).access?.can_edit === false;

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
  // A dataset made with "Prepare data" says which datasets it came from.
  const derivation = useQuery({
    queryKey: ['derivation', dataSourceId],
    queryFn: () => dataPrepApi.derivation(dataSourceId as string),
    enabled: !!dataSourceId,
    staleTime: 60_000,
    retry: false,
  });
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
    refetchInterval: (q) =>
      (q.state.data ?? []).some((r) => r.status === 'queued' || r.status === 'running')
        ? 5000
        : false,
  });

  const catalogById = useMemo(
    () => new Map<string, StepCard>((catalog.data ?? []).map((c) => [c.id, c])),
    [catalog.data],
  );
  const text = useOpText(catalogById);
  const problemText = useProblemText();

  // ── Local edit state — re-synced whenever a *different* spec version
  //    loads (initial open, or navigating between versions), but left
  //    alone on background refetches of the same version so in-progress
  //    edits are never clobbered.
  const [baseSteps, setBaseSteps] = useState<PipelineSpecStep[]>([]);
  const [modelSelection, setModelSelection] = useState<ModelSelection>({ mode: 'single' });
  // Cost of the LLM candidates the user confirmed (Models step); sent when training starts.
  const [llmConfirmUsd, setLlmConfirmUsd] = useState<number | null>(null);
  // Recipes: while the Columns part shows a variant, `steps` are that variant's
  // (they live in `modelSelection.recipe_variants`); everywhere else the base's.
  const recipeParam = searchParams.get('recipe');
  const variant =
    readPlace(searchParams).stage === 'columns'
      ? (variantsOf(modelSelection).find((v) => v.id === recipeParam) ?? null)
      : null;
  const steps = variant ? variant.steps : baseSteps;
  const variantId = variant?.id ?? null;
  function setSteps(next: PipelineSpecStep[]) {
    if (variantId) setModelSelection((ms) => setVariantSteps(ms, variantId, next));
    else setBaseSteps(next);
  }
  /** Steps being edited as a whole, not saved into `steps` yet. */
  const [drafts, setDrafts] = useState<Record<string, PipelineSpecStep>>({});
  const [undo, setUndo] = useState<{
    id: string;
    message: string;
    steps: PipelineSpecStep[];
    /** Only when the notice undoes more than the steps. */
    modelSelection?: ModelSelection;
    drafts?: Record<string, PipelineSpecStep>;
  } | null>(null);
  /** The unsaved edits on screen were brought back from a kept draft. */
  const [restored, setRestored] = useState<{ at: number } | null>(null);
  /** The edits on screen are stored in this browser: leaving loses nothing. */
  const [draftKept, setDraftKept] = useState(false);
  /** Another tab of this browser wrote this version's draft (when, ms). */
  const [otherTabAt, setOtherTabAt] = useState<number | null>(null);
  /** Bumps to write the edits on screen again ("keep mine"). */
  const [resave, setResave] = useState(0);
  /** Draft of another version the person does not want to see here. */
  const [otherDismissed, setOtherDismissed] = useState<string | null>(null);
  /** Re-reads the model form when the selection is replaced from outside it. */
  const [formKey, setFormKey] = useState(0);
  /** What the editor held when it was loaded / last autosaved. */
  const lastKept = useRef<string | null>(null);
  /** There has been unsaved work on the loaded version. */
  const hadWork = useRef(false);
  const [newColumns, setNewColumns] = useState<Record<string, string[]>>({});
  const [validation, setValidation] = useState<PipelineSpecValidateResponse | null>(null);
  const [commentsOpen, setCommentsOpen] = useState(false);
  // Version history: the comparison, "duplicate" and "restore" dialogs and the message of the next save.
  const [compareOpen, setCompareOpen] = useState(false);
  const [duplicateOf, setDuplicateOf] = useState<PipelineSpecRead | null>(null);
  const [restoreOf, setRestoreOf] = useState<PipelineSpecRead | null>(null);
  const [saveAsOpen, setSaveAsOpen] = useState(false);
  const [loadedForSpecId, setLoadedForSpecId] = useState<string | null>(null);
  /** The Run this session dispatched. Watched live on the review part. */
  const [executedRunId, setExecutedRunId] = useState<string | null>(null);
  const [trainingRunId, setTrainingRunId] = useState<string | null>(null);
  const [backgroundRunId, setBackgroundRunId] = useState<string | null>(null);
  /** Strip of a run kept on screen until its end has been told (see `chipRunId`). */
  const [stickyChipRunId, setStickyChipRunId] = useState<string | null>(null);
  /** A notice of something done on its own (saved a version, training finished). */
  const [notice, setNotice] = useState<{ id: string; message: string; actionLabel?: string; onAction?: () => void } | null>(null);
  /** Version the last Train saved first (for the notice). */
  const savedAs = useRef<number | null>(null);
  /** Pipeline family the run state above belongs to. Saving or training
   *  moves to a new version of the same family (keep the run state); opening
   *  a different pipeline in the same mounted page must drop it. */
  const runStateFamilyId = useRef<string | null>(null);
  /** Step open in the editor on the previous render. */
  const lastEditing = useRef<string | null>(null);
  /** A save is moving to its new version: unfinished drafts stay. */
  const keepDrafts = useRef(false);

  const draftStore = usePipelineDraft({
    userId,
    projectId,
    family: spec.data?.family_id,
    specId: spec.data?.id ?? specId,
    enabled: !readOnly,
    // The kept copy is no longer this tab's: leaving must ask again.
    onOtherTab: () => {
      setDraftKept(false);
      setOtherTabAt(Date.now());
    },
  });
  const keptDraft =
    spec.data && draftStore.current?.specId === spec.data.id ? draftStore.current : null;

  /** Puts kept edits back on screen. */
  function applyDraft(draft: PipelineDraft) {
    setBaseSteps(draft.steps);
    setModelSelection(normalizeModelSelection(draft.modelSelection));
    setDrafts(draft.open);
    setValidation(null);
    setUndo(null);
    setRestored({ at: draft.at });
    setDraftKept(true);
    setFormKey((k) => k + 1);
    lastKept.current = null;
    hadWork.current = true;
  }

  useEffect(() => {
    if (spec.data && loadedForSpecId !== spec.data.id) {
      if (runStateFamilyId.current !== null && runStateFamilyId.current !== spec.data.family_id) {
        setExecutedRunId(null);
        setTrainingRunId(null);
        setBackgroundRunId(null);
        setStickyChipRunId(null);
      }
      runStateFamilyId.current = spec.data.family_id;
      const loaded = spec.data.steps;
      setBaseSteps(loaded);
      setModelSelection(normalizeModelSelection(spec.data.model_selection));
      const keep = keepDrafts.current;
      keepDrafts.current = false;
      // Another version: what was being edited belongs to the old one and must
      // not be settled into this one.
      if (!keep) lastEditing.current = null;
      setDrafts((d) =>
        keep
          ? Object.fromEntries(
              Object.entries(d).filter(([id, draft]) => {
                const step = loaded.find((s) => s.id === id);
                return step && !same(step, draft);
              }),
            )
          : {},
      );
      setUndo(null);
      setValidation(null);
      setRestored(null);
      setDraftKept(false);
      lastKept.current = null;
      hadWork.current = false;
      if (!keep && keptDraft && !draftIsSaved(keptDraft, spec.data)) applyDraft(keptDraft);
      setLoadedForSpecId(spec.data.id);
    }
  }, [spec.data, loadedForSpecId, keptDraft]);
  /** False between a version arriving and its steps being in the editor. */
  const loaded = !!spec.data && loadedForSpecId === spec.data.id;

  const target = experiment.data?.target ?? null;
  // Time series: the target (the series itself) stays pickable, because
  // invertible transforms may act on it; every other column is exogenous.
  const isForecast = experiment.data?.task === 'time_series';
  const profileColumns = useMemo(() => profile.data?.columns ?? [], [profile.data]);
  // The series' index, never a step input: the chosen date column, else the
  // one the server finds when saving (exactly one column that looks like a date).
  const explicitDate = isForecast ? (modelSelection.forecast?.date_column ?? null) : null;
  const dateColumn = useMemo(() => {
    if (!isForecast) return null;
    if (explicitDate) return explicitDate;
    const found = likelyDateColumns(profileColumns, target);
    return found.length === 1 ? found[0]! : null;
  }, [isForecast, explicitDate, profileColumns, target]);
  const availableColumns = useMemo(
    () =>
      Object.fromEntries(
        profileColumns
          .filter((c) => (isForecast || c.name !== target) && c.name !== explicitDate)
          .map((c) => [c.name, c.kind as string]),
      ),
    [profileColumns, target, isForecast, explicitDate],
  );
  const ctx = useMemo<WizardContext>(
    () => ({ isForecast, target, dateColumn }),
    [isForecast, target, dateColumn],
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
  const modelIds = useMemo(() => (models.data ?? []).map((m) => m.id), [models.data]);
  const metricIds = useMemo(() => (metrics.data ?? []).map((m) => m.id), [metrics.data]);

  // ── Where we are (URL) ───────────────────────────────────────────

  const { stage, op: opParam, explicit } = readPlace(searchParams);
  const editingStep =
    stage === 'columns' ? (steps.find((s) => s.id === opParam) ?? null) : null;
  const editingId = editingStep?.id ?? null;

  function go(next: StageKey, stepId: string | null = null) {
    const params = placeParams(searchParams, next, stepId);
    // Results, with one of its models open: up to the list.
    if (next === 'results' && stage === 'results') for (const p of ['model', 'mtab']) params.delete(p);
    if (params.toString() !== searchParams.toString()) setSearchParams(params);
  }
  /** Same step, other params (a run, a model, a deployment). */
  function setPlace(values: Record<string, string | null>, replace = false) {
    const params = new URLSearchParams(searchParams);
    for (const [k, v] of Object.entries(values)) {
      if (v === null) params.delete(k);
      else params.set(k, v);
    }
    setSearchParams(params, { replace });
  }

  // Opened without saying which step: the one this person left it on.
  const family = spec.data?.family_id ?? null;
  const left = usePlaces(userId, projectId).places[family ?? '']?.search ?? null;
  // ...unless something was already touched here (it would be lost).
  const touched = useRef(false);
  const restoring = !explicit && !!left && !touched.current && left !== searchParams.toString();
  useEffect(() => {
    if (restoring && left) setSearchParams(new URLSearchParams(left), { replace: true });
  }, [restoring, left, setSearchParams]);
  useEffect(() => {
    if (family && explicit) rememberPlace(userId, projectId, family, searchParams.toString());
  }, [family, explicit, userId, projectId, searchParams]);
  const openStep = (stepId: string) => go('columns', stepId);
  const closeStep = () => go('columns');

  const rootRef = useRef<HTMLDivElement>(null);
  const shellTop = useShellTop(rootRef, !!spec.data);

  // Land on the heading of the part just opened (not on the first render).
  const shownStage = useRef<StageKey | null>(null);
  useEffect(() => {
    if (!spec.data) return;
    const first = shownStage.current === null;
    const changed = shownStage.current !== stage;
    shownStage.current = stage;
    if (first || !changed) return;
    const root = rootRef.current;
    if (root && root.getBoundingClientRect().top < 0) root.scrollIntoView?.({ block: 'start' });
    root?.querySelector<HTMLElement>('[data-stage-heading]')?.focus({ preventScroll: true });
  }, [stage, spec.data]);

  // ── Changing the steps ───────────────────────────────────────────

  function changeSteps(next: PipelineSpecStep[], undoMessage?: string) {
    setUndo(undoMessage ? { id: newStepId(), message: undoMessage, steps } : null);
    setSteps(next);
    setValidation(null);
    // A draft of a step that just changed elsewhere would undo that change.
    // ...except turning it on / off or its columns changing, which merge.
    setDrafts((d) =>
      Object.fromEntries(
        Object.entries(d).flatMap(([id, draft]) => {
          const before = steps.find((s) => s.id === id);
          const after = next.find((s) => s.id === id);
          if (!before || !after) return [];
          if (same(before, after)) return [[id, draft]];
          if (!same({ ...before, enabled: after.enabled, columns: after.columns }, after)) return [];
          const gone = before.columns.filter((c) => !after.columns.includes(c));
          const added = after.columns.filter((c) => !before.columns.includes(c));
          const columns = [
            ...draft.columns.filter((c) => !gone.includes(c) && !added.includes(c)),
            ...added,
          ];
          return [[id, { ...draft, enabled: after.enabled, columns }]];
        }),
      ),
    );
  }

  /** The draft as it would be stored. */
  function stored(draft: PipelineSpecStep): PipelineSpecStep {
    return { ...draft, params: normalizeParams(catalogById.get(draft.type), draft.params) };
  }

  const problemOf = (draft: PipelineSpecStep) =>
    stepProblems(
      replaceStep(steps, { ...stored(draft), enabled: true }),
      profileColumns,
      catalogById,
      ctx,
    )[draft.id] ?? null;

  /** The pipeline with every finished draft in it: what a save sends. */
  const effectiveSteps = useMemo(
    () =>
      Object.values(drafts).reduce(
        (all, draft) =>
          problemOf(draft) ? all : replaceStep(all, stored(draft), catalogById),
        steps,
      ),
    // `problemOf` / `stored` only read what is listed here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [steps, drafts, profileColumns, catalogById, ctx],
  );
  /** What a save sends: the base steps and the selection, each with its finished drafts. */
  const savedSteps = variant ? baseSteps : effectiveSteps;
  const savedSelection = useMemo(
    () => (variantId ? setVariantSteps(modelSelection, variantId, effectiveSteps) : modelSelection),
    [modelSelection, variantId, effectiveSteps],
  );
  const unfinished = useMemo(
    () =>
      new Set(
        Object.values(drafts)
          .filter((d) => {
            const step = steps.find((s) => s.id === d.id);
            return step && !same(step, d) && effectiveSteps.find((s) => s.id === d.id) === step;
          })
          .map((d) => d.id),
      ),
    [drafts, steps, effectiveSteps],
  );

  function dropDraft(id: string) {
    setDrafts((d) => Object.fromEntries(Object.entries(d).filter(([k]) => k !== id)));
  }

  /** Put a finished draft into the pipeline; an unfinished one stays a draft. */
  function settleDraft(id: string) {
    const draft = drafts[id];
    const index = steps.findIndex((s) => s.id === id);
    if (!draft || index < 0 || problemOf(draft)) return;
    const next = stored(draft);
    if (!same(next, steps[index])) {
      changeSteps(replaceStep(steps, next, catalogById), t('undo.stepSaved', { index: index + 1 }));
    }
    dropDraft(id);
  }

  // Leaving a step any other way than Cancel (Back, another step, another
  // part) keeps what was done to it.
  const settle = useRef(settleDraft);
  settle.current = settleDraft;
  useEffect(() => {
    // Wait until the steps on screen are the ones of this version.
    if (!loaded) return;
    const previous = lastEditing.current;
    lastEditing.current = editingId;
    if (previous && previous !== editingId) settle.current(previous);
  }, [editingId, loaded]);

  function handleDeleteStep(stepId: string) {
    const index = steps.findIndex((s) => s.id === stepId);
    if (index < 0) return;
    dropDraft(stepId);
    changeSteps(removeStep(steps, stepId), t('undo.stepRemoved', { index: index + 1 }));
    if (stepId === editingId) closeStep();
  }

  function handlePreviewResult(
    stepId: string,
    column: string,
    result: PipelineStepPreviewResponse,
  ) {
    if (result.status !== 'ok') return;
    const key = newColumnsKey(stepId, column);
    setNewColumns((m) => (same(m[key], result.added_columns) ? m : { ...m, [key]: result.added_columns }));
  }

  // ── Recommendations ───────────────────────────────────────────────

  const recommendationsQuery = useQuery({
    queryKey: ['data-sources', dataSourceId, 'recommendations', target],
    queryFn: () =>
      dataSourcesApi.recommendations(dataSourceId!, { target_column: target ?? undefined }),
    enabled: !!dataSourceId && experiment.isSuccess,
    staleTime: 5 * 60 * 1000,
  });
  const dismissals = useQuery({
    queryKey: ['pipeline-specs', specId, 'recommendation-dismissals'],
    queryFn: () => pipelineSpecsApi.recommendationDismissals(specId),
    enabled: !!specId && !!dataSourceId,
  });
  const allowStepType = useMemo(
    () =>
      isForecast
        ? (type: string) =>
            (catalogById.get(type)?.time_series_scopes ?? []).includes('exogenous')
        : undefined,
    [isForecast, catalogById],
  );
  const recommendations = useMemo(() => {
    const hidden = dismissals.data?.rules ?? [];
    return (recommendationsQuery.data?.recommendations ?? []).filter(
      (r) => !hidden.includes(r.rule) && (!allowStepType || allowStepType(r.step.type)),
    );
  }, [recommendationsQuery.data, dismissals.data, allowStepType]);

  /** Recommendations with nothing left to apply show as added. */
  const appliedStepIds = useMemo(() => {
    const rows = boardRows(profileColumns, steps, catalogById, ctx);
    return recommendations
      .filter((rec) => {
        const card = catalogById.get(rec.step.type);
        if (card && isAcrossColumns(card)) return steps.some((s) => s.type === rec.step.type);
        const mine = rows.filter(
          (r) => !r.block && (rec.step.columns.length === 0 || rec.step.columns.includes(r.name)),
        );
        return (
          steps.some((s) => s.id === rec.step.id) ||
          (mine.length > 0 &&
            mine.every((r) => r.ops.length > 0 && !columnSuggestions(r, [rec], catalogById, ctx).length))
        );
      })
      .map((rec) => rec.step.id);
  }, [recommendations, profileColumns, steps, catalogById, ctx]);

  /** Same mapping as picking the operation for each of its columns. */
  function acceptRecommendation(step: PipelineSpecStep): string | null {
    if (steps.some((s) => s.id === step.id)) return step.id;
    const card = catalogById.get(step.type);
    if (card && isAcrossColumns(card)) {
      changeSteps(
        [...steps, step],
        t('undo.stepAdded', { op: text.name(step), index: steps.length + 1 }),
      );
      return step.id;
    }
    const columns =
      step.columns.length > 0
        ? step.columns
        : boardRows(profileColumns, steps, catalogById, ctx)
            .filter((r) => columnSuggestions(r, recommendations, catalogById, ctx).some((x) => x.step.id === step.id))
            .map((r) => r.name);
    if (columns.length === 0) return null;
    const r = applyOperation(steps, columns, step, {
      catalogById,
      ctx,
      newId: newStepId,
      preferredId: step.id,
    });
    changeSteps(r.steps, t('undo.applied', { count: columns.length }));
    return r.stepIdByColumn[columns[0]!] ?? null;
  }

  // ── LLM pipeline assistant ───────────────────────────────────────
  //
  // Accepting only replaces the local edit state; the user still saves (new
  // version) and runs. The LLM never persists or runs anything.

  function handleApplySuggestion(next: {
    steps: PipelineSpecStep[];
    modelSelection: ModelSelection;
  }) {
    changeSteps(next.steps);
    // The assistant only knows the base: variants stay as they are.
    setModelSelection(withVariants(next.modelSelection, variantsOf(modelSelection)));
  }

  // ── Save / Check / Run ───────────────────────────────────────────

  const dirty = useMemo(() => {
    if (!spec.data || loadedForSpecId !== spec.data.id) return false;
    return (
      !same(savedSteps, spec.data.steps) ||
      !same(savedSelection, normalizeModelSelection(spec.data.model_selection))
    );
  }, [savedSteps, savedSelection, spec.data, loadedForSpecId]);

  // ── Keeping unsaved edits ────────────────────────────────────────

  // The server's copy can arrive after the editor opened (another device):
  // only while nothing was changed here.
  useEffect(() => {
    if (!loaded || !spec.data || !keptDraft || hadWork.current || dirty) return;
    if (draftIsSaved(keptDraft, spec.data)) draftStore.clear(keptDraft.specId, keptDraft.at);
    else applyDraft(keptDraft);
    // `draftStore` is new on every render; what it holds is in `keptDraft`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, spec.data, keptDraft, dirty]);

  useEffect(() => {
    if (!loaded || !spec.data || readOnly) return;
    const content = JSON.stringify([baseSteps, modelSelection, drafts]);
    if (content === lastKept.current) return;
    const first = lastKept.current === null;
    lastKept.current = content;
    if (dirty || unfinished.size > 0) {
      // Just restored: it is stored already (keep when it was changed).
      const at = first && restored ? restored.at : Date.now();
      hadWork.current = true;
      setDraftKept(
        draftStore.save({
          v: 1,
          specId: spec.data.id,
          version: spec.data.version,
          steps: baseSteps,
          modelSelection,
          open: drafts,
          at,
        }),
      );
    } else if (hadWork.current) {
      hadWork.current = false;
      draftStore.clear(spec.data.id);
      setRestored(null);
      setDraftKept(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, spec.data, readOnly, baseSteps, modelSelection, drafts, dirty, unfinished, resave]);

  function discardDraft() {
    if (!spec.data) return;
    setUndo({ id: newStepId(), message: t('draft.discarded'), steps: baseSteps, modelSelection, drafts });
    setBaseSteps(spec.data.steps);
    setModelSelection(normalizeModelSelection(spec.data.model_selection));
    setDrafts({});
    setValidation(null);
    setRestored(null);
    setFormKey((k) => k + 1);
    // The open transformation may not exist any more; the step stays.
    if (editingId) closeStep();
  }

  const otherDraft =
    draftStore.other &&
    draftStore.other.specId !== otherDismissed &&
    !supersededBy.has(draftStore.other.specId) &&
    spec.data &&
    !draftIsSaved(draftStore.other, spec.data)
      ? draftStore.other
      : null;

  // History entries of versions this tab saved over are this same page.
  const samePage = (path: string) =>
    [...supersededBy].flat().some(
      (id) =>
        path === editorPath(id) && newestOf(supersededBy, id) === newestOf(supersededBy, specId),
    );
  // Only while the editor (and so the dialog) is on screen: an error page must never hold anyone.
  // Edits kept as a draft come back on their own: nothing to ask then.
  const guard = useLeaveGuard(loaded && (dirty || unfinished.size > 0) && !draftKept, samePage);
  // Back landed on an entry of a replaced version: same page, newest version.
  const { bypass } = guard;
  const newestPath = editorPath(specId);
  useEffect(() => {
    if (specId !== routeSpecId) bypass(() => nav(`${newestPath}${search}`, { replace: true }));
  }, [specId, routeSpecId, newestPath, search, nav, bypass]);

  const searchRef = useRef(search);
  searchRef.current = search;
  const save = useMutation({
    mutationFn: (opts: { force?: boolean; label?: string } | void) =>
      pipelineSpecsApi.update(specId, {
        name: spec.data?.name,
        // Asked for explicitly: a new version on top of one saved meanwhile.
        expect_latest: !opts?.force,
        steps: savedSteps,
        model_selection: savedSelection,
        // Always explicit: without it the server keeps the saved variants, so
        // removing the last one would never stick.
        recipe_variants: savedSelection.recipe_variants ?? [],
        label: (opts?.label ?? '').trim() || null,
      }),
    onSuccess: (updated) => {
      keepDrafts.current = true;
      draftStore.clear(specId);
      if (updated.id !== specId) supersededBy.set(specId, updated.id);
      // Already in the cache: the editor stays on screen (scroll, search,
      // ticked rows) instead of loading the version it has just sent.
      qc.setQueryData(['pipeline-specs', updated.id], updated);
      qc.invalidateQueries({ queryKey: ['pipeline-specs'] });
      // Same part, same open step, on the new version.
      guard.bypass(() =>
        nav(`${editorPath(updated.id)}${searchRef.current}`, { replace: true }),
      );
    },
  });

  const restore = useMutation({
    mutationFn: (target: PipelineSpecRead) => pipelineSpecsApi.restore(target.id),
    onSuccess: (restored) => {
      setRestoreOf(null);
      setCompareOpen(false);
      qc.setQueryData(['pipeline-specs', restored.id], restored);
      qc.invalidateQueries({ queryKey: ['pipeline-specs'] });
      nav(`${editorPath(restored.id)}${searchRef.current}`);
    },
  });

  /** Every check / run must act on a *persisted* version — save first if
   *  there are local edits, otherwise reuse the current id. */
  async function ensureSaved(): Promise<{ id: string; savedVersion: number | null }> {
    if (!dirty) return { id: specId, savedVersion: null };
    const updated = await save.mutateAsync();
    return { id: updated.id, savedVersion: updated.version };
  }

  const checkAction = useMutation({
    mutationFn: async () => {
      const { id } = await ensureSaved();
      return pipelineSpecsApi.validate(id, availableColumns);
    },
    onSuccess: setValidation,
  });

  // Where the next training runs: '' = the mymlflow server, else a compute agent id.
  const [computeAgentId, setComputeAgentId] = useState('');
  const trainAction = useMutation({
    mutationFn: async () => {
      if (!dataSourceId) throw new Error(t('editor.noDataSourceError'));
      const withLlm = (modelSelection.llm?.candidates.length ?? 0) > 0;
      if (withLlm && llmConfirmUsd === null) throw new Error(t('llm.needConfirm'));
      const { id, savedVersion } = await ensureSaved();
      savedAs.current = savedVersion;
      return pipelineSpecsApi.execute(id, {
        data_source_id: dataSourceId,
        ...(computeAgentId ? { compute_agent_id: computeAgentId } : {}),
        ...(withLlm ? { llm_confirm_usd: llmConfirmUsd } : {}),
      });
    },
    onSuccess: (run) => {
      if (savedAs.current !== null) {
        setNotice({
          id: run.id,
          message: t('editor.savedAndTraining', { version: savedAs.current }),
        });
        savedAs.current = null;
      }
      setExecutedRunId(run.id);
      setTrainingRunId(run.id);
      setBackgroundRunId(null);
      // Train, Results and Deploy now talk about the new run.
      setSearchParams(
        (prev) => {
          const params = new URLSearchParams(prev);
          for (const p of ['run', 'model', 'mtab', 'tab', 'sort', 'pick', 'page', 'a', 'b', 'view', 'dmodel']) {
            params.delete(p);
          }
          return params;
        },
        { replace: true },
      );
      qc.invalidateQueries({ queryKey: ['runs', 'for-experiment'] });
    },
  });

  /** Prefer the run this session launched; otherwise adopt whichever run
   *  of this pipeline's experiment is still in flight, so reopening the
   *  editor mid-run still shows live status. */
  const watchedRunId =
    executedRunId ??
    (runs.data ?? []).find((r) => r.status === 'queued' || r.status === 'running')?.id ??
    null;
  const sortedRuns = useMemo(
    () => [...(runs.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at)),
    [runs.data],
  );
  const latestRun = sortedRuns[0] ?? null;
  // The run on screen: the one chosen (if it is still there), else the one in
  // progress, else the newest with results.
  const runParam = searchParams.get('run');
  const chosenRun =
    runParam && (!runs.data || runParam === executedRunId || sortedRuns.some((r) => r.id === runParam))
      ? runParam
      : null;
  const shownRunId =
    chosenRun ??
    watchedRunId ??
    sortedRuns.find((r) => r.status === 'succeeded')?.id ??
    latestRun?.id ??
    null;
  const deployments = usePipelineDeployments(wsId, sortedRuns);
  /** Another run: its own tab, sort, picks and model. */
  const chooseRun = (id: string) =>
    setPlace({ run: id, model: null, mtab: null, sort: null, pick: null, page: null, a: null, b: null, dmodel: null });

  // A run in flight is shown the same way however the page was reached (just
  // started, reloaded, another step): the full panel on Train, a strip elsewhere.
  const inFlightRunId = sortedRuns.find((r) => r.status === 'queued' || r.status === 'running')?.id ?? null;
  const liveRunId = backgroundRunId ? null : (trainingRunId ?? inFlightRunId);
  const wantedChipRunId = backgroundRunId ?? (stage !== 'train' ? (trainingRunId ?? inFlightRunId) : null);
  useEffect(() => {
    if (wantedChipRunId && wantedChipRunId !== stickyChipRunId) setStickyChipRunId(wantedChipRunId);
  }, [wantedChipRunId, stickyChipRunId]);
  // Said once, on the step a new pipeline opens at; moving to another step is the answer.
  const welcome = searchParams.get('welcome');
  const coachKind: CoachKind | null =
    (welcome === 'new' && stage === 'columns') || (welcome === 'case' && stage === 'train')
      ? welcome
      : null;
  const chipRunId = wantedChipRunId ?? (stage !== 'train' ? stickyChipRunId : null);

  // ── What is wrong, in words ──────────────────────────────────────

  const problems = useMemo(() => {
    const out: Record<string, string> = {};
    for (const e of validation?.errors ?? []) out[e.step_id] = validationErrorText(e);
    // Wait for the profile: without it nothing can be told apart from missing.
    const found = profile.data ? stepProblems(steps, profileColumns, catalogById, ctx) : {};
    for (const [id, p] of Object.entries(found)) out[id] = problemText(p);
    return out;
  }, [validation, profile.data, steps, profileColumns, catalogById, ctx, problemText]);

  // The data doctor: one cached request shared by the data stage, the train step and the flow bar.
  const doctor = useDoctor(dataSourceId, target, experiment.data?.task);
  const doctorCtx = { steps: effectiveSteps, selection: modelSelection, newStepId };
  const isDoctorFixApplied = (fix: DoctorFix) => isFixApplied(fix, effectiveSteps, modelSelection);
  const doctorBlockers = openCounts(doctor.data, isDoctorFixApplied).blocker;
  function applyDoctorFix(fix: DoctorFix) {
    const result = applyFix(fix, doctorCtx);
    if (!result) return;
    if (result.steps) changeSteps(result.steps);
    if (result.selection) setModelSelection(result.selection);
    if (result.go) go(result.go);
  }
  const doctorPanel = (compact: boolean) => (
    <DataDoctor
      dataSourceId={dataSourceId}
      target={target}
      task={experiment.data?.task}
      compact={compact}
      readOnly={readOnly}
      onFix={applyDoctorFix}
      isApplied={isDoctorFixApplied}
    />
  );

  const preflightProps = {
    specId,
    projectId,
    dataSourceId,
    name: spec.data?.name ?? '',
    datasetId: spec.data?.dataset_id,
    target: target ?? null,
    steps: effectiveSteps,
    selection: modelSelection,
    newStepId,
    modelName: (id: string) => models.data?.find((m) => m.id === id)?.name ?? id,
    readOnly,
    onSteps: (next: PipelineSpecStep[]) => changeSteps(next),
    onSelection: setModelSelection,
    onGo: go,
    onOpenStep: openStep,
    onCreated: (id: string) => nav(editorPath(id)),
  };

  const task = experiment.data?.task;
  const blockerKey = task
    ? trainBlocker(task, modelSelection, profile.data?.shape.rows ?? null)
    : 'algorithms.step.reasonNone';
  const autoMode = modelSelection.automl?.mode;
  const modeLabel = autoMode && autoMode !== 'manual' ? tAutoml('review.mode', { mode: tAutoml(`mode.${autoMode}.name`) }) : null;
  const listedNames = entriesFromSelection(modelSelection).map((e) => {
    const name = models.data?.find((m) => m.id === e.id)?.name ?? e.id;
    if (!task || !recipesAvailable(task)) return name;
    const r = e.recipe;
    const recipe =
      !r || r.mode === 'base'
        ? t('recipes.baseShort')
        : r.mode === 'auto'
          ? t('recipes.auto')
          : (variantsOf(modelSelection).find((v) => v.id === r.variant_id)?.name ?? t('recipes.missing'));
    return `${name} × ${recipe}`;
  });
  // A mode other than Manual picks the algorithms itself; the list is not used.
  const modelNames = modeLabel ? [modeLabel] : listedNames;

  if (spec.isLoading || restoring) {
    return <p className="text-sm text-ink-500 dark:text-ink-400">{t('editor.loading')}</p>;
  }
  // A failed background refresh keeps the editor (and its unsaved edits) on screen.
  if (!spec.data) {
    return <p className="error">{errorMessage(spec.error) || t('editor.notFound')}</p>;
  }

  const running = !!latestRun && (latestRun.status === 'queued' || latestRun.status === 'running');
  const runState: StageState =
    latestRun?.status === 'succeeded' ? 'done' : latestRun?.status === 'failed' ? 'problem' : 'todo';
  // While the runs load (or failed to), nothing can be said about them.
  const runsKnown = !!runs.data || !!executedRunId;
  const trainedRuns = sortedRuns.filter((r) => r.status === 'succeeded').length;
  const stages: Record<StageKey, StageInfo> = {
    data: {
      state:
        !dataSourceId || profile.error || doctorBlockers > 0
          ? 'problem'
          : profile.data
            ? 'done'
            : 'todo',
      summary: doctorBlockers > 0
        ? tData('doctor.stage.blockers', { count: doctorBlockers })
        : profile.data
        ? t('canvas.rows', {
            count: profile.data.shape.rows,
            formatted: formatInteger(profile.data.shape.rows),
          })
        : dataSourceId
          ? t('datasetStrip.unnamed')
          : t('datasetStrip.none'),
    },
    columns: {
      state: Object.keys(problems).length > 0 ? 'problem' : steps.length > 0 ? 'done' : 'todo',
      summary: t('stages.summary.columns', { count: steps.length }),
    },
    models: {
      state:
        blockerKey === null
          ? 'done'
          : blockerKey === 'algorithms.step.reasonNone'
            ? 'todo'
            : 'problem',
      summary: t('stages.summary.models', { count: modelNames.length }),
    },
    train: {
      state: runState,
      summary: running
        ? t('stages.summary.training')
        : latestRun?.status === 'succeeded'
          ? t('stages.summary.trained')
          : latestRun?.status === 'failed'
            ? t('stages.summary.failed')
            : t('stages.summary.notTrained'),
    },
    results: {
      state: trainedRuns > 0 ? 'done' : 'todo',
      summary:
        trainedRuns > 0
          ? t('stages.summary.results', { count: trainedRuns })
          : runsKnown
            ? t('stages.summary.trainFirst')
            : '',
    },
    deploy: {
      state: deployments.items.length > 0 ? 'done' : 'todo',
      summary:
        deployments.items.length > 0
          ? t('stages.summary.deploy', { count: deployments.items.length })
          : trainedRuns > 0
            ? t('stages.summary.notDeployed')
            : runsKnown
              ? t('stages.summary.trainFirst')
              : '',
    },
  };

  const newestSpecId = (versions.data ?? []).reduce<{ id: string; version: number } | null>(
    (acc, v) => (!acc || v.version > acc.version ? { id: v.id, version: v.version } : acc),
    null,
  )?.id;
  // The editor keeps what is typed by itself; a version is made on purpose (here) or when training.
  const versionsAction: HeaderAction = {
    label: t('versions.menuWith', { version: spec.data.version }),
    icon: GitCompare,
    menu: [
      ...(versions.data && versions.data.length > 0
        ? [
            { type: 'heading' as const, label: t('versions.menu') },
            ...[...versions.data]
              .sort((x, y) => y.version - x.version)
              .map((v) => ({
                label: versionOption(t('list.version', { version: v.version }), v.label),
                hint: v.id === spec.data.id ? t('versions.openNow') : undefined,
                onSelect: () => {
                  if (v.id !== spec.data.id) nav(editorPath(v.id));
                },
              })),
            { type: 'separator' as const },
          ]
        : []),
      {
        label: save.isPending ? t('states.saving', { ns: 'common' }) : t('versions.saveAs'),
        icon: Save,
        disabled: !dirty || save.isPending || readOnly,
        title: !dirty ? t('versions.saveAsNothing') : undefined,
        onSelect: () => setSaveAsOpen(true),
      },
      ...(versions.data && versions.data.length > 1
        ? [{ label: t('versions.compare'), icon: GitCompare, onSelect: () => setCompareOpen(true) }]
        : []),
      ...(!readOnly && versions.data && versions.data.length > 1 && newestSpecId && spec.data.id !== newestSpecId
        ? [
            {
              label: t('versions.restoreMenu'),
              icon: RotateCcw,
              onSelect: () => setRestoreOf(spec.data),
            },
          ]
        : []),
    ],
  };
  const onPreview: PreviewFn | undefined = dataSourceId
    ? (previewSteps, stepId) =>
        pipelineSpecsApi.previewStep(spec.data.id, {
          steps: previewSteps,
          step_id: stepId,
          available_columns: availableColumns,
          rows: 5,
        })
    : undefined;
  const busy = save.isPending || readOnly;
  const finishedNoticeValue = (runId: string) => ({
    id: `done-${runId}`,
    message: t('editor.trainingDone'),
    actionLabel: t('editor.seeResults'),
    onAction: () => {
      setNotice(null);
      nav(runLinks.results(runId));
    },
  });
  const finishedNotice = (runId: string) => () => {
    setNotice(finishedNoticeValue(runId));
    setBackgroundRunId(null);
    setTrainingRunId(null);
    setStickyChipRunId(null);
  };
  const latestElsewhere = (() => {
    const p = save.error ? parseApiError(save.error) : null;
    const id = p?.code === 'pipeline_changed_elsewhere' ? p.params.latest_id : null;
    return typeof id === 'string' ? id : null;
  })();
  const trainErr = trainAction.error && trainAction.error !== save.error ? trainAction.error : null;

  // ── Recipes (Columns part) ───────────────────────────────────────

  const variants = variantsOf(modelSelection);
  const showRecipes = !!task && recipesAvailable(task);
  function chooseRecipe(id: string | null) {
    setUndo(null);
    setValidation(null);
    setPlace({ recipe: id, op: null });
  }
  function newVariant(name: string) {
    const r = addVariant(modelSelection, name, baseSteps);
    setModelSelection(r.selection);
    chooseRecipe(r.id);
  }
  function removeVariant(id: string) {
    setUndo({
      id: newStepId(),
      message: t('recipes.deleted', { name: variants.find((v) => v.id === id)?.name ?? '' }),
      steps: baseSteps,
      modelSelection,
      drafts: {},
    });
    setModelSelection(deleteVariant(modelSelection, id));
    setFormKey((k) => k + 1);
    chooseRecipe(null);
  }

  const stepList = (
    <StepList
      steps={steps}
      text={text}
      activeStepId={editingId}
      problems={problems}
      unfinished={unfinished}
      onOpen={openStep}
      onMove={(from, to) => changeSteps(moveStep(steps, from, to))}
      onRemove={handleDeleteStep}
      onDuplicate={(id) => changeSteps(duplicateStep(steps, id).steps)}
      onToggleEnabled={(id) => changeSteps(toggleEnabled(steps, id))}
      disabled={busy}
    />
  );
  const draft = editingStep ? (drafts[editingStep.id] ?? editingStep) : null;
  const draftProblem = draft ? problemOf(draft) : null;

  return (
    // One scroll container (the page): no fixed heights and no nested
    // vertical scroll boxes, which would trap the wheel.
    <RunLinksContext.Provider value={runLinks}>
    <div
      ref={rootRef}
      onPointerDownCapture={() => (touched.current = true)}
      onKeyDownCapture={() => (touched.current = true)}
      style={{ '--shell-top': `${shellTop}px` } as CSSProperties}
      className="flex pb-14 scroll-mt-[calc(var(--shell-top)+16px)] flex-col gap-4 [--pipe-top:calc(var(--shell-top)+45px)] xl:[--pipe-top:var(--shell-top)]"
    >
      <DesktopHint id="pipeline-studio" />
      <header className="space-y-2">
        <PageHeader
          title={displayExperimentName(spec.data.name)}
          meta={
            <span className="inline-flex flex-wrap items-center gap-2 align-middle">
              <span className="pill-neutral" data-testid="current-version">
                {t('list.version', { version: spec.data.version })}
              </span>
              <HelpTip id="studio.pipelineVersion" />
              <SaveStatus dirty={dirty} kept={draftKept} state={draftStore.state} />
              {dirty && <HelpTip id="studio.savedVersion" />}
              {spec.data.label && (
                <span className="text-[12.5px] text-ink-600 dark:text-ink-300" data-testid="version-label">
                  “{spec.data.label}”
                </span>
              )}
              {spec.data.restored_from_version ? (
                <span className="text-[12.5px] text-ink-600 dark:text-ink-300">
                  {t('versions.restoredFrom', { version: spec.data.restored_from_version })}
                </span>
              ) : null}
              {spec.data.forked_from && (
                <span className="text-[12.5px] text-ink-600 dark:text-ink-300">
                  <Link
                    to={editorPath(spec.data.forked_from.spec_id)}
                    className="text-accent-700 underline-offset-2 hover:underline dark:text-accent-300"
                  >
                    {t(spec.data.forked_from.deleted ? 'versions.forkedFromDeleted' : 'versions.forkedFrom', {
                      name: spec.data.forked_from.name,
                      version: spec.data.forked_from.version,
                    })}
                  </Link>
                </span>
              )}
            </span>
          }
          secondary={[versionsAction]}
          overflow={[
            {
              label: t('editor.comments'),
              icon: MessageSquare,
              onSelect: () => setCommentsOpen(true),
            },
            {
              label: t('versions.duplicate'),
              icon: Copy,
              onSelect: () => setDuplicateOf(spec.data),
              disabled: readOnly,
            },
          ]}
        />
        {chipRunId && (
          <TrainingChip
            key={chipRunId}
            runId={chipRunId}
            onFinished={finishedNotice(chipRunId)}
            onDismiss={() => {
              setBackgroundRunId(null);
              setTrainingRunId(null);
              setStickyChipRunId(null);
            }}
          />
        )}
        <VersionContext
          current={{ id: spec.data.id, version: spec.data.version }}
          versions={(versions.data ?? []).map((v) => ({ id: v.id, version: v.version }))}
          runVersion={sortedRuns.find((r) => r.id === shownRunId)?.pipeline_spec_version ?? null}
          showRun={stage === 'train' || stage === 'results' || stage === 'deploy'}
          onOpen={(id) => {
            // Same part of the pipeline, but not an open transformation the other version may not have.
            const p = new URLSearchParams(search);
            p.delete('op');
            const q = p.toString();
            nav(`${editorPath(id)}${q ? `?${q}` : ''}`);
          }}
        />
        {coachKind && !restored && (
          <StageCoach
            kind={coachKind}
            steps={steps.length}
            models={modelNames.length}
            onDismiss={() => setSearchParams((prev) => { const n = new URLSearchParams(prev); n.delete('welcome'); return n; }, { replace: true })}
          />
        )}
        {otherTabAt !== null && !restored && (
          <OtherTabBanner
            canLoad={!!keptDraft}
            onLoad={() => {
              if (keptDraft) applyDraft(keptDraft);
              setOtherTabAt(null);
            }}
            onKeep={() => {
              lastKept.current = null;
              setOtherTabAt(null);
              setResave((n) => n + 1);
            }}
          />
        )}
        {restored && (
          <RestoredDraftBanner
            at={restored.at}
            version={spec.data.version}
            newest={Math.max(spec.data.version, ...(versions.data ?? []).map((v) => v.version))}
            onDiscard={discardDraft}
          />
        )}
        {otherDraft && !restored && (
          <OtherDraftBanner
            at={otherDraft.at}
            version={otherDraft.version}
            onOpen={() => nav(editorPath(otherDraft.specId))}
            onDiscard={() => {
              draftStore.clear(otherDraft.specId, otherDraft.at);
              setOtherDismissed(otherDraft.specId);
            }}
          />
        )}
        {readOnly && (
          <p
            data-testid="read-only-note"
            role="status"
            className="rounded-[12px] border border-[#ececef] bg-ink-50 px-3.5 py-2.5 text-[12.5px] text-ink-700 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-200"
          >
            {t('editor.readOnly')}
          </p>
        )}
        {save.error && (
          <p className="error flex flex-wrap items-center gap-2" role="alert">
            {errorMessage(save.error)}
            {latestElsewhere && (
              <Button onClick={() => nav(`${editorPath(latestElsewhere)}${search}`)}>
                {t('editor.openLatest')}
              </Button>
            )}
            {latestElsewhere && (
              <Button onClick={() => save.mutate({ force: true })} disabled={save.isPending}>
                {t('editor.saveAnyway')}
              </Button>
            )}
          </p>
        )}
        {!dataSourceId && <p className="error">{t('editor.noDataSource')}</p>}
      </header>

      {!wide && <StageTabs current={stage} stages={stages} onGo={go} />}

      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[248px_minmax(0,1fr)]">
        {wide && (
          <aside className="sticky top-[calc(var(--pipe-top)+16px)] space-y-3">
            <StageList current={stage} stages={stages} onGo={go} />
            {(stage === 'columns' || stage === 'models' || stage === 'train') && stepList}
          </aside>
        )}

        <div className="min-w-0">
          {stage === 'data' && (
            <PipelineDataStage
              spec={spec.data}
              wsId={wsId}
              projectId={projectId}
              profile={profile.data}
              loading={profile.isLoading}
              error={profile.error ? errorMessage(profile.error) : null}
              target={target}
              isForecast={isForecast}
              exploreHref={
                dataSourceId
                  ? `/workspaces/${wsId}/datasets/${dataSourceId}/profile?project=${projectId}`
                  : null
              }
              readOnly={readOnly}
              doctor={doctorPanel(false)}
              unsaved={dirty || unfinished.size > 0}
              onCopied={(copy) => nav(`${editorPath(copy.id)}?step=data`)}
            />
          )}

          {stage === 'columns' && editingStep && draft && (
            <StepEditor
              key={editingStep.id}
              step={editingStep}
              draft={draft}
              steps={steps}
              catalog={stepCatalog}
              catalogById={catalogById}
              profileColumns={profileColumns}
              ctx={ctx}
              text={text}
              problem={draftProblem ? problemText(draftProblem) : null}
              modelIds={modelIds}
              metricIds={metricIds}
              onPreview={onPreview}
              onPreviewResult={handlePreviewResult}
              onDraft={(d) => setDrafts((all) => ({ ...all, [d.id]: d }))}
              onSave={() => {
                settleDraft(editingStep.id);
                closeStep();
              }}
              onCancel={() => {
                dropDraft(editingStep.id);
                closeStep();
              }}
              onBack={closeStep}
              onRemove={() => handleDeleteStep(editingStep.id)}
              disabled={busy}
            />
          )}

          {stage === 'columns' && !editingStep && (
            <div className="space-y-4">
              <DatasetStrip
                profile={profile.data}
                loading={profile.isLoading}
                target={target}
                isForecast={isForecast}
                dateColumn={dateColumn}
                onOpenData={dataSourceId ? () => go('data') : null}
                builtFrom={derivation.data?.derived ? (derivation.data.upstream.map((u) => u.name ?? '').filter(Boolean)) : undefined}
              />
              {isForecast && target && (
                <p
                  data-testid="forecast-steps-note"
                  className="rounded-[12px] border border-accent-200 bg-accent-50/60 px-3.5 py-2.5 text-[12.5px] text-ink-700 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-200"
                >
                  <Trans
                    t={t}
                    i18nKey="editor.forecastStepsNote"
                    values={{ target }}
                    components={{ mono: <span className="font-mono" /> }}
                  />
                </p>
              )}
              {showRecipes && (
                <RecipeSwitcher
                  variants={variants}
                  activeId={variantId}
                  onSelect={chooseRecipe}
                  onNew={newVariant}
                  onRename={(id, name) => setModelSelection(renameVariant(modelSelection, id, name))}
                  onDelete={removeVariant}
                  usesOf={(id) => variantUses(modelSelection, id)}
                  readOnly={readOnly}
                  lockedReason={unfinished.size > 0 ? t('recipes.locked') : null}
                />
              )}
              {isForecast && (
                <p
                  data-testid="recipes-forecast-note"
                  className="text-[12.5px] text-ink-500 dark:text-ink-400"
                >
                  {t('recipes.forecastNote')}
                </p>
              )}
              {!wide && stepList}
              {profile.data && catalog.data ? (
                <div>
                  <ColumnBoard
                    key={`${spec.data.family_id}:${variantId ?? ''}`}
                    steps={steps}
                    profileColumns={profileColumns}
                    catalog={stepCatalog}
                    catalogById={catalogById}
                    ctx={ctx}
                    text={text}
                    recommendations={recommendations}
                    problems={problems}
                    newColumns={newColumns}
                    modelIds={modelIds}
                    metricIds={metricIds}
                    onPreview={onPreview}
                    onPreviewResult={handlePreviewResult}
                    onChange={changeSteps}
                    onOpenStep={openStep}
                    disabled={busy}
                  />
                  <AcrossColumns
                    steps={steps}
                    profileColumns={profileColumns}
                    catalog={stepCatalog}
                    catalogById={catalogById}
                    ctx={ctx}
                    text={text}
                    recommendations={recommendations}
                    newId={newStepId}
                    onAdd={(step) => {
                      changeSteps(
                        [...steps, step],
                        t('undo.stepAdded', { op: text.name(step), index: steps.length + 1 }),
                      );
                      openStep(step.id);
                    }}
                    onOpenStep={openStep}
                    disabled={busy}
                  />
                </div>
              ) : (
                <p className="text-[13px] text-ink-500 dark:text-ink-400" role="status">
                  {!dataSourceId
                    ? t('board.noSource')
                    : profile.error || catalog.error
                      ? `${t('board.noProfile')} ${errorMessage(profile.error ?? catalog.error)}`
                      : t('board.loading')}
                </p>
              )}
              {/* The LLM assistant only knows tabular pipelines. */}
              {!isForecast && !variant && (
                <PipelineAssistantPanel
                  workspaceId={wsId}
                  pipelineSpecId={spec.data.id}
                  steps={steps}
                  modelSelection={modelSelection}
                  catalogById={catalogById}
                  models={models.data ?? []}
                  onApply={handleApplySuggestion}
                  disabled={busy}
                />
              )}
              {!isForecast && !variant && projectId && supportsAutoFe(experiment.data?.task) && (
                <AutoFeaturePanel
                  projectId={projectId}
                  dataSourceId={dataSourceId}
                  target={target}
                  task={experiment.data?.task ?? null}
                  steps={steps}
                  readOnly={readOnly || isDemoUser}
                  disabled={busy}
                  onKeep={(kept, columns) =>
                    changeSteps(
                      appendKept(steps, kept),
                      t('autofe.kept', { count: columns.length }),
                    )
                  }
                />
              )}
              {dataSourceId && (
                <RecommendationsPanel
                  dataSourceId={dataSourceId}
                  pipelineSpecId={spec.data.id}
                  targetColumn={target}
                  catalogById={catalogById}
                  onAccept={acceptRecommendation}
                  onEditColumns={(step) => {
                    const id = acceptRecommendation(step);
                    if (id) openStep(id);
                  }}
                  appliedStepIds={appliedStepIds}
                  disabled={busy}
                  allowStepType={allowStepType}
                  defaultOpen={false}
                />
              )}
            </div>
          )}

          {stage === 'models' && (
            <section aria-labelledby="models-stage-title">
              <div className="flex items-center gap-1.5">
              <h2
                id="models-stage-title"
                tabIndex={-1}
                data-stage-heading
                className="text-[17px] font-semibold text-ink-900 focus:outline-none dark:text-ink-50"
              >
                {t('modelsStage.title')}
              </h2>
              <HelpTip id="studio.modelsStage" />
              </div>
              <p className="mb-3 mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">
                {t('modelsStage.lead')}
              </p>
              {task && !models.data && (
                <p role="status" data-testid="models-loading" className="text-[13px] text-ink-500 dark:text-ink-400">
                  {t('modelsStage.loading')}
                </p>
              )}
              {task && models.data && (
                <AlgorithmsStep
                  // A new version re-reads the stored selection.
                  key={`${loadedForSpecId ?? ''}:${formKey}`}
                  task={task}
                  models={models.data}
                  modelSelection={modelSelection}
                  onChange={setModelSelection}
                  disabled={busy}
                  trainError={trainErr}
                  datasetRows={profile.data?.shape.rows ?? null}
                  datasetColumns={profileColumns}
                  steps={baseSteps}
                  target={target}
                  workspaceId={wsId}
                  dateColumns={profileColumns.map((c) => c.name).filter((n) => n !== target)}
                  dateCandidates={likelyDateColumns(profileColumns, target)}
                  groupColumns={groupColumnCandidates(
                    profileColumns.map((c) => c.name),
                    target,
                    steps,
                  )}
                />
              )}
              {task === 'classification' && (
                <LlmCandidatesPanel
                  specId={specId}
                  dataSourceId={dataSourceId}
                  llm={modelSelection.llm}
                  onChange={(llm) => {
                    const next: ModelSelection = { ...modelSelection };
                    delete next.llm;
                    setModelSelection(llm ? { ...next, llm } : next);
                  }}
                  confirmedUsd={llmConfirmUsd}
                  onConfirm={setLlmConfirmUsd}
                  disabled={busy}
                />
              )}
            </section>
          )}

          {stage === 'models' && <PreflightPanel {...preflightProps} silent />}
          {stage === 'train' &&
            (liveRunId ? (
              <TrainingOverlay
                key={liveRunId}
                runId={liveRunId}
                onBackground={() => {
                  setBackgroundRunId(liveRunId);
                  setTrainingRunId(null);
                }}
                onSucceeded={() => {
                  setTrainingRunId(null);
                  setNotice(finishedNoticeValue(liveRunId));
                  void qc.invalidateQueries({ queryKey: ['runs', 'for-experiment'] });
                }}
                onBackToAlgorithms={() => {
                  setTrainingRunId(null);
                  setExecutedRunId(null);
                  void qc.invalidateQueries({ queryKey: ['runs', 'for-experiment'] });
                  go('models');
                }}
              />
            ) : (
              <ReviewStage
                dataset={profile.data?.name ?? t('datasetStrip.unnamed')}
                target={target}
                steps={steps}
                text={text}
                models={modelNames}
                problems={problems}
                otherErrors={(validation?.errors ?? [])
                  .filter((e) => !steps.some((s) => s.id === e.step_id))
                  .map(validationErrorText)}
                validColumns={validation?.valid ? validation.remaining_columns.length : null}
                checking={checkAction.isPending}
                checkError={
                  checkAction.error && checkAction.error !== save.error
                    ? errorMessage(checkAction.error)
                    : null
                }
                onCheck={() => checkAction.mutate()}
                training={trainAction.isPending}
                runInFlight={!!inFlightRunId}
                trainError={trainErr ? (parseTrainError(trainErr)?.message ?? errorMessage(trainErr)) : null}
                blocker={readOnly ? t('editor.readOnlyTrain') : blockerKey ? tExperiments(blockerKey) : null}
                onTrain={() => trainAction.mutate()}
                dirty={dirty}
                onGo={go}
                onOpenStep={openStep}
                doctor={doctorPanel(true)}
                preflight={<PreflightPanel {...preflightProps} />}
                compute={
                  <ComputeTargetPicker
                    wsId={wsId}
                    value={computeAgentId}
                    onChange={setComputeAgentId}
                    disabled={readOnly || trainAction.isPending}
                  />
                }
                estimate={
                  task && wsId ? (
                    <RunEstimateCard
                      className="mt-4"
                      workspaceId={wsId}
                      task={task}
                      rows={profile.data?.shape.rows}
                      cols={profile.data?.shape.cols}
                      nModels={modelNames.length || undefined}
                    />
                  ) : null
                }
                onResults={shownRunId ? () => go('results') : null}
              >
                {shownRunId && (
                  <PipelineTrainRun runs={sortedRuns} runId={shownRunId} onRun={chooseRun} />
                )}
              </ReviewStage>
            ))}

          <Suspense
            fallback={
              <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
                {t('editor.loading')}
              </p>
            }
          >
          {(stage === 'results' || stage === 'deploy') && runs.error && !runs.data && (
            <RetryErrorCard
              title={t('resultsStage.runsError')}
              error={runs.error}
              onRetry={() => void runs.refetch()}
            />
          )}
          {(stage === 'results' || stage === 'deploy') && !runsKnown && !runs.error && (
            <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
              {t('editor.loading')}
            </p>
          )}
          {stage === 'results' && runsKnown && (
            <PipelineResultsStage
              runs={sortedRuns}
              runId={shownRunId}
              onRun={chooseRun}
              onGo={go}
              onDeploy={(trialId) => {
                const params = placeParams(searchParams, 'deploy');
                params.set('dmodel', trialId);
                if (shownRunId) params.set('run', shownRunId);
                setSearchParams(params);
              }}
            />
          )}

          {stage === 'deploy' && runsKnown && (
            <PipelineDeployStage
              wsId={wsId}
              readOnly={readOnly}
              runs={sortedRuns}
              runId={chosenRun ?? sortedRuns.find((r) => r.status === 'succeeded')?.id ?? null}
              onRun={chooseRun}
              onGo={go}
              trialId={searchParams.get('dmodel')}
              deploymentId={searchParams.get('deployment')}
              onDeployment={(id) => setPlace({ deployment: id }, true)}
            />
          )}
          </Suspense>

          {!editingStep && !(stage === 'train' && liveRunId) && !(stage === 'results' && searchParams.get('model')) && (
            <StageNav
              current={stage}
              onGo={go}
              nextMuted={
                (stage === 'models' && blockerKey !== null) ||
                ((stage === 'train' || stage === 'results') && trainedRuns === 0)
              }
            />
          )}
        </div>
      </div>

      {notice && !undo && (
        <NoticeToast
          key={notice.id}
          message={notice.message}
          actionLabel={notice.actionLabel}
          onAction={notice.onAction}
          onDismiss={() => setNotice(null)}
        />
      )}
      {undo && (
        <UndoToast
          key={undo.id}
          message={undo.message}
          onUndo={() => {
            if (undo.modelSelection) setBaseSteps(undo.steps);
            else setSteps(undo.steps);
            if (undo.modelSelection) {
              setModelSelection(undo.modelSelection);
              setDrafts(undo.drafts ?? {});
              setFormKey((k) => k + 1);
            }
            setValidation(null);
            setUndo(null);
          }}
          onDismiss={() => setUndo(null)}
        />
      )}

      <ConfirmDialog
        open={guard.asking}
        title={t('leave.title')}
        body={t('leave.body')}
        confirmLabel={t('leave.confirm')}
        onConfirm={guard.leave}
        onClose={guard.stay}
      />

      <SaveVersionDialog
        open={saveAsOpen}
        pending={save.isPending}
        error={null}
        nextVersion={Math.max(spec.data.version, ...(versions.data ?? []).map((v) => v.version)) + 1}
        onClose={() => setSaveAsOpen(false)}
        onSave={(label) =>
          // The result (or the conflict with its way out) is shown once, in the header.
          save.mutate({ label }, { onSettled: () => setSaveAsOpen(false) })
        }
      />
      <PipelineVersionDiff
        open={compareOpen}
        onClose={() => setCompareOpen(false)}
        versions={versions.data ?? []}
        currentId={spec.data.id}
        task={experiment.data?.task}
        canEdit={!readOnly}
        onRestore={setRestoreOf}
        onDuplicate={setDuplicateOf}
      />
      <DuplicateDialog
        spec={duplicateOf}
        wsId={wsId}
        projectId={projectId}
        onClose={() => setDuplicateOf(null)}
        unsaved={dirty}
        onCreated={(created) => nav(editorPath(created.id))}
      />
      <ConfirmDialog
        open={restoreOf !== null}
        danger={false}
        title={t('versions.restoreTitle', { version: restoreOf?.version ?? 0 })}
        body={t('versions.restoreBody', { version: restoreOf?.version ?? 0 })}
        confirmLabel={t('versions.restoreSubmit')}
        pending={restore.isPending}
        error={restore.error ? errorMessage(restore.error) : undefined}
        onConfirm={() => restoreOf && restore.mutate(restoreOf)}
        onClose={() => setRestoreOf(null)}
      />

      <Dialog
        open={commentsOpen}
        onClose={() => setCommentsOpen(false)}
        title={t('editor.comments')}
        description={t('editor.commentsBody')}
        size="md"
      >
        <CommentsPanel target="pipeline_spec" targetId={spec.data.id} projectId={projectId} />
      </Dialog>
    </div>
    </RunLinksContext.Provider>
  );
}
