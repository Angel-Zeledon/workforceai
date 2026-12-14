/**
 * Run-detail action dialogs: Tune / Ensemble (single-trial actions) and
 * Blend / Stack (multi-trial ensembles).
 *
 * One file, four dialogs — they share the same plumbing (open/close,
 * mutation, success toast, query invalidation), and only the body
 * (which engine knobs to expose) varies.
 *
 * On submit:
 *   - Tune / Ensemble POST a trial action; Blend / Stack POST to the
 *     ensembles API (`POST /runs/{id}/ensembles`) and read their choices
 *     (blend methods, meta-learners) from `GET /runs/{id}/ensembles/options`.
 *   - Backend returns 202 immediately; worker emits events into the run
 *     event stream and writes a new Trial row when finished.
 *   - We invalidate the trials list query so the UI catches up via the
 *     run's existing polling/refresh.
 *   - We also fire onSubmitted so the parent can open the event drawer.
 */

import { Star } from 'lucide-react';
import { useEffect, useId, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Dialog } from './Dialog';
import { hpoApi, runsApi } from '@/api/endpoints';
import type { HpoDefaults } from '@/api/types';
import { useNavigate } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { blendMethodText, ensembleErrorMessage } from './ensembles/ensembleText';
import { MAX_ESTIMATORS, MIN_ESTIMATORS, clampEstimators } from './trialActionLimits';
import { formatFixed } from '@/i18n/format';
import { HelpTip } from '@/components/ui/HelpTip';
import { HpoRunOptions } from '@/components/HpoRunOptions';
import { HpoSpaceEditor } from '@/components/HpoSpaceEditor';
import { cleanSpace, validateSpace } from '@/components/hpoSpace';

// ─── Tune ────────────────────────────────────────────────────────

const TUNE_OPTIMIZE_CHOICES: Record<string, string[]> = {
  classification: ['AUC', 'PR-AUC', 'Accuracy', 'Recall', 'Precision', 'F1', 'Kappa', 'MCC'],
  regression: ['R2', 'MAE', 'MSE', 'RMSE', 'RMSLE', 'MAPE'],
};

export function TuneDialog({
  open,
  onClose,
  onSubmitted,
  runId,
  trialId,
  modelLabel,
  task,
  workspaceId,
  projectId,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted?: () => void;
  runId: string;
  trialId: string;
  modelLabel: string;
  task: string | null | undefined;
  /** With the project, lets tuning run as an optimization study (the model's own search space). */
  workspaceId?: string | null;
  projectId?: string | null;
}) {
  const defaults = useQuery({
    queryKey: ['hpo', 'defaults', runId, trialId],
    queryFn: () => hpoApi.defaults(runId, trialId),
    enabled: open && !!workspaceId && !!projectId,
    retry: false,
  });
  const study = !!workspaceId && !!projectId && defaults.data?.supported === true;
  // Until the engine has answered, nothing is shown that could submit the wrong path; if it
  // cannot serve this model (other task types, no search space) the plain random search stays.
  const waiting = !!workspaceId && !!projectId && defaults.isPending && !defaults.isError;
  if (study && workspaceId && projectId && defaults.data) {
    return (
      <HpoTuneDialog
        open={open}
        onClose={onClose}
        trialId={trialId}
        modelLabel={modelLabel}
        workspaceId={workspaceId}
        projectId={projectId}
        defaults={defaults.data}
      />
    );
  }
  return (
    <LegacyTuneDialog
      open={open}
      onClose={onClose}
      onSubmitted={onSubmitted}
      runId={runId}
      trialId={trialId}
      modelLabel={modelLabel}
      task={task}
      loading={waiting}
    />
  );
}

/** Tune as an optimization study: goal, number of trials, search method and early stopping. */
function HpoTuneDialog({
  open,
  onClose,
  trialId,
  modelLabel,
  workspaceId,
  projectId,
  defaults,
}: {
  open: boolean;
  onClose: () => void;
  trialId: string;
  modelLabel: string;
  workspaceId: string;
  projectId: string;
  defaults: HpoDefaults;
}) {
  const { t } = useTranslation('hpo');
  const uid = useId();
  const qc = useQueryClient();
  const nav = useNavigate();
  const task = defaults.task === 'regression' ? 'regression' : 'classification';
  const options = useQuery({
    queryKey: ['hpo', 'options', workspaceId, task],
    queryFn: () => hpoApi.options(workspaceId, task),
    enabled: open,
  });
  const [metric, setMetric] = useState(defaults.objectives[0]?.metric ?? '');
  const [trialsText, setTrialsText] = useState(String(defaults.max_trials));
  const [sampler, setSampler] = useState(defaults.sampler || 'tpe');
  const [pruner, setPruner] = useState('none');
  const [space, setSpace] = useState(defaults.space);
  const [agentId, setAgentId] = useState('');
  const [trainBest, setTrainBest] = useState(false);
  const spaceErrors = validateSpace(space);
  const maxTrials = options.data?.limits.max_trials;
  // Typed freely (an empty box is allowed while typing); clamped to the plan's limit when sent.
  const trials = Math.max(1, Math.min(maxTrials ?? 500, Math.round(Number(trialsText)) || 1));
  const direction =
    options.data?.metrics.find((m) => m.metric === metric)?.direction ??
    defaults.objectives[0]?.direction ??
    'maximize';
  const mut = useMutation({
    mutationFn: () =>
      hpoApi.create(projectId, {
        ...(agentId ? { agent_id: agentId } : {}),
        ...(trainBest ? { train_best: true } : {}),
        source_trial_id: trialId,
        spec: {
          space: cleanSpace(space),
          objectives: [{ metric, direction }],
          sampler: { name: sampler },
          pruner: pruner === 'none' ? null : { name: pruner },
          budget: { max_trials: trials, parallelism: 1 },
          cv: { folds: defaults.folds },
        },
      }),
    onSuccess: (s) => {
      void qc.invalidateQueries({ queryKey: ['hpo', 'studies', projectId] });
      onClose();
      nav(`/workspaces/${workspaceId}/projects/${projectId}/optimization/${s.id}`);
    },
  });
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('tune.title', { model: modelLabel })}
      description={t('tune.description')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          mut.mutate();
        }}
      >
        {options.isPending ? <p className="text-sm text-ink-500">{t('tune.loading')}</p> : null}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor={`${uid}-metric`} className="mb-1 block text-xs text-ink-500 dark:text-ink-400">
              {t('tune.goal')}
            </label>
            <select id={`${uid}-metric`} className="input" value={metric} onChange={(e) => setMetric(e.target.value)}>
              {(options.data?.metrics ?? defaults.objectives).map((m) => (
                <option key={m.metric} value={m.metric}>
                  {m.metric}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor={`${uid}-trials`} className="mb-1 block text-xs text-ink-500 dark:text-ink-400">
              {t('tune.trials')}
            </label>
            <input
              id={`${uid}-trials`}
              type="number"
              min={1}
              max={maxTrials}
              className="input"
              value={trialsText}
              onChange={(e) => setTrialsText(e.target.value)}
              onBlur={() => setTrialsText(String(trials))}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor={`${uid}-sampler`} className="mb-1 inline-flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
                {t('tune.sampler')}
              </label>
              <HelpTip id="runs.hpoSampler" />
            </div>
            <select id={`${uid}-sampler`} className="input" value={sampler} onChange={(e) => setSampler(e.target.value)}>
              {(options.data?.samplers ?? [{ name: sampler, available: true }]).map((sm) => (
                <option key={sm.name} value={sm.name} disabled={!sm.available}>
                  {sm.name}
                  {sm.available ? '' : ` (${t('dialog.samplerOff')})`}
                </option>
              ))}
            </select>
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor={`${uid}-pruner`} className="mb-1 inline-flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
                {t('tune.pruner')} 
              </label>
              <HelpTip id="runs.hpoPruner" />
            </div>
            <select id={`${uid}-pruner`} className="input" value={pruner} onChange={(e) => setPruner(e.target.value)}>
              <option value="none">{t('dialog.pruner_none')}</option>
              {(options.data?.pruners ?? []).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
        </div>
        <HpoSpaceEditor space={space} onChange={setSpace} rangesOnly />
        <HpoRunOptions
          wsId={workspaceId}
          agentId={agentId}
          onAgent={setAgentId}
          trainBest={trainBest}
          onTrainBest={setTrainBest}
          canTrainBest={defaults.objectives.length === 1}
        />
        {mut.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(mut.error)}</p>
        )}
        <DialogFooter
          onClose={onClose}
          submitting={mut.isPending}
          submitLabel={t('tune.start')}
          disabled={!options.data || !metric || space.length === 0 || spaceErrors.length > 0}
        />
      </form>
    </Dialog>
  );
}

/** Plain random search, kept for the models the optimization engine does not cover. */
function LegacyTuneDialog({
  open,
  onClose,
  onSubmitted,
  runId,
  trialId,
  modelLabel,
  task,
  loading,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted?: () => void;
  runId: string;
  trialId: string;
  modelLabel: string;
  task: string | null | undefined;
  loading: boolean;
}) {
  const { t } = useTranslation('runs');
  const uid = useId();
  const qc = useQueryClient();
  const [nIter, setNIter] = useState(10);
  const [optimize, setOptimize] = useState<string>('');

  // Suggest a sensible default optimize metric on open. Classification is left
  // automatic: PR-AUC when the class looked for is rare, AUC for two classes,
  // Accuracy for more (audit H5).
  useEffect(() => {
    if (!open) return;
    if (task === 'classification') setOptimize('');
    else if (task === 'regression') setOptimize('R2');
  }, [open, task]);

  const mut = useMutation({
    mutationFn: () =>
      runsApi.trialTune(runId, trialId, {
        n_iter: nIter,
        ...(optimize ? { optimize } : {}),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      onClose();
      onSubmitted?.();
    },
  });

  const metricChoices =
    task && TUNE_OPTIMIZE_CHOICES[task] ? TUNE_OPTIMIZE_CHOICES[task] : [];

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('trialActions.tuneTitle', { model: modelLabel })}
      description={t('trialActions.tuneDescription')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          mut.mutate();
        }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor={`${uid}-iter`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
              {t('trialActions.iterations')}
            </label>
            <input
              id={`${uid}-iter`}
              aria-describedby={`${uid}-iter-hint`}
              type="number"
              min={1}
              max={500}
              className="input"
              value={nIter}
              onChange={(e) => setNIter(Math.max(1, Number(e.target.value) || 1))}
            />
            <p id={`${uid}-iter-hint`} className="text-[11px] text-ink-500 dark:text-ink-400 mt-1">
              {t('trialActions.iterationsHint')}
            </p>
          </div>
          <div>
            <label htmlFor={`${uid}-optimize`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
              {t('trialActions.optimize')}
            </label>
            <select
              id={`${uid}-optimize`}
              aria-describedby={`${uid}-optimize-hint`}
              className="input"
              value={optimize}
              onChange={(e) => setOptimize(e.target.value)}
            >
              <option value="">{t('trialActions.engineDefault')}</option>
              {metricChoices.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
            <p id={`${uid}-optimize-hint`} className="text-[11px] text-ink-500 dark:text-ink-400 mt-1">
              {task === 'classification' && !optimize
                ? t('trialActions.optimizeAutoClassification')
                : t('trialActions.optimizeHint')}
              {task === 'classification' && !optimize && <HelpTip id="terms.pr_auc" />}
            </p>
          </div>
        </div>
        {mut.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(mut.error)}</p>
        )}
        <DialogFooter
          onClose={onClose}
          submitting={mut.isPending}
          submitLabel={t('trialActions.tuneSubmit')}
          disabled={loading}
        />
      </form>
    </Dialog>
  );
}

// ─── Ensemble (Bagging / Boosting on a single trial) ─────────────

export function EnsembleDialog({
  open,
  onClose,
  onSubmitted,
  runId,
  trialId,
  modelLabel,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted?: () => void;
  runId: string;
  trialId: string;
  modelLabel: string;
}) {
  const { t } = useTranslation('runs');
  const uid = useId();
  const qc = useQueryClient();
  const [method, setMethod] = useState<'Bagging' | 'Boosting'>('Bagging');
  const [n, setN] = useState(10);
  const mut = useMutation({
    mutationFn: () =>
      runsApi.trialEnsemble(runId, trialId, { method, n_estimators: n }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      onClose();
      onSubmitted?.();
    },
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('trialActions.ensembleTitle', { model: modelLabel })}
      description={t('trialActions.ensembleDescription')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          mut.mutate();
        }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div>
            <span id={`${uid}-method`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">{t('trialActions.method')}</span>
            <div
              role="group"
              aria-labelledby={`${uid}-method`}
              aria-describedby={`${uid}-method-hint`}
              className="inline-flex w-full rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-0.5">
              {(['Bagging', 'Boosting'] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  aria-pressed={method === m}
                  onClick={() => setMethod(m)}
                  className={`flex-1 px-3 py-1.5 rounded text-xs font-medium transition-colors ${
                    method === m
                      ? 'bg-ink-900 text-white dark:bg-white dark:text-ink-900'
                      : 'text-ink-600 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50'
                  }`}
                >
                  {t(`trialActions.methods.${m}`)}
                </button>
              ))}
            </div>
            <p id={`${uid}-method-hint`} className="text-[11px] text-ink-500 dark:text-ink-400 mt-1">{t('trialActions.methodHint')}</p>
          </div>
          <div>
            <label htmlFor={`${uid}-n`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
              {t('trialActions.estimators')}
            </label>
            <input
              id={`${uid}-n`}
              aria-describedby={`${uid}-n-hint`}
              type="number"
              min={MIN_ESTIMATORS}
              max={MAX_ESTIMATORS}
              className="input"
              value={n}
              onChange={(e) => setN(clampEstimators(Number(e.target.value)))}
            />
            <p id={`${uid}-n-hint`} className="text-[11px] text-ink-500 dark:text-ink-400 mt-1">
              {t('trialActions.estimatorsHint', { min: MIN_ESTIMATORS, max: MAX_ESTIMATORS })}
            </p>
          </div>
        </div>
        {mut.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(mut.error)}</p>
        )}
        <DialogFooter
          onClose={onClose}
          submitting={mut.isPending}
          submitLabel={t(`trialActions.start${method}`)}
        />
      </form>
    </Dialog>
  );
}

// ─── Calibrate (probabilities that match observed rates) ─────────

const CALIBRATION_METHODS = ['sigmoid', 'isotonic'] as const;

export function CalibrateDialog({
  open,
  onClose,
  onSubmitted,
  runId,
  trialId,
  modelLabel,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted?: () => void;
  runId: string;
  trialId: string;
  modelLabel: string;
}) {
  const { t } = useTranslation('runs');
  const uid = useId();
  const qc = useQueryClient();
  const [method, setMethod] = useState<(typeof CALIBRATION_METHODS)[number]>('sigmoid');
  const mut = useMutation({
    mutationFn: () => runsApi.trialCalibrate(runId, trialId, { method }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      onClose();
      onSubmitted?.();
    },
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('trialActions.calibrateTitle', { model: modelLabel })}
      description={t('trialActions.calibrateDescription')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          mut.mutate();
        }}
      >
        <fieldset>
          <legend className="mb-1 flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
            {t('trialActions.calibrationMethod')}
            <HelpTip id="terms.calibration" />
          </legend>
          <div className="space-y-2">
            {CALIBRATION_METHODS.map((m) => (
              <label
                key={m}
                htmlFor={`${uid}-${m}`}
                className="flex cursor-pointer items-start gap-2 rounded-md border border-ink-200 p-2.5 text-[13px] dark:border-ink-800"
              >
                <input
                  id={`${uid}-${m}`}
                  type="radio"
                  name={`${uid}-method`}
                  className="mt-0.5"
                  checked={method === m}
                  onChange={() => setMethod(m)}
                />
                <span>
                  <span className="block font-medium text-ink-900 dark:text-ink-50">
                    {t(`trialActions.calibrationMethods.${m}`)}
                  </span>
                  <span className="block text-[11.5px] text-ink-500 dark:text-ink-400">
                    {t(`trialActions.calibrationMethodHints.${m}`)}
                  </span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        {mut.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(mut.error)}</p>
        )}
        <DialogFooter
          onClose={onClose}
          submitting={mut.isPending}
          submitLabel={t('trialActions.calibrateSubmit')}
        />
      </form>
    </Dialog>
  );
}

// ─── Shared source picker ───────────────────────────────────────
//
// Blend / Stack now own their source selection inside the dialog. This
// keeps the UX discoverable (explicit buttons on the run page) and lets
// callers either start from a pre-checked selection (row checkboxes) or
// a blank slate.

interface PickableTrial {
  id: string;
  model_id: string;
  metrics: Record<string, number | string>;
  is_best: boolean;
  has_artifact?: boolean;
}

function SourcePicker({
  trials,
  selected,
  onToggle,
  primaryMetric,
  nameOf,
}: {
  trials: PickableTrial[];
  selected: Set<string>;
  onToggle: (id: string) => void;
  primaryMetric: string | null;
  nameOf: (id: string) => string;
}) {
  const { t } = useTranslation('runs');
  if (trials.length === 0) {
    return (
      <p className="text-sm text-ink-500 dark:text-ink-400 px-2 py-6 text-center">{t('trialActions.noSources')}</p>
    );
  }
  return (
    <div className="rounded-md border border-ink-200 dark:border-ink-800 overflow-hidden">
      <div className="px-3 py-2 text-[11px] uppercase tracking-wide text-ink-500 dark:text-ink-400 border-b border-ink-200 dark:border-ink-800 bg-ink-50/60 dark:bg-ink-950/40 flex items-center justify-between">
        <span>{t('trialActions.pickSources')}</span>
        <span className="tabular-nums">{t('trialActions.selectedCount', { count: selected.size })}</span>
      </div>
      <ul className="max-h-72 overflow-y-auto divide-y divide-ink-200 dark:divide-ink-800">
        {trials.map((trial) => {
          const disabled = trial.has_artifact === false;
          const checked = selected.has(trial.id);
          const primary =
            primaryMetric && typeof trial.metrics[primaryMetric] === 'number'
              ? formatFixed(trial.metrics[primaryMetric] as number, 4)
              : null;
          return (
            <li key={trial.id}>
              <label
                className={`flex items-center gap-3 px-3 py-2 text-sm cursor-pointer ${
                  checked
                    ? 'bg-accent-50/60 dark:bg-accent-500/10'
                    : 'hover:bg-ink-50 dark:hover:bg-ink-950/40'
                } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
                title={disabled ? t('trialActions.noPipeline') : undefined}
              >
                <input
                  type="checkbox"
                  className="accent-accent-500"
                  checked={checked}
                  disabled={disabled}
                  onChange={() => onToggle(trial.id)}
                />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-medium text-ink-900 dark:text-ink-50 truncate">
                      {nameOf(trial.model_id)}
                    </span>
                    {trial.is_best && (
                      <span className="text-warn-500" title={t('trialActions.best')}>
                        <Star className="h-3.5 w-3.5 fill-current" aria-hidden />
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-ink-500 dark:text-ink-400 font-mono truncate">
                    {trial.model_id}
                  </div>
                </div>
                {primary && (
                  <span className="font-mono text-xs tabular-nums text-ink-700 dark:text-ink-300">
                    {primaryMetric} {primary}
                  </span>
                )}
              </label>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function useToggleSet(initial: string[] | undefined, open: boolean) {
  const [set, setSet] = useState<Set<string>>(new Set(initial ?? []));
  // Reset selection each time the dialog opens so it doesn't carry stale
  // state from a prior invocation.
  useEffect(() => {
    if (open) setSet(new Set(initial ?? []));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const toggle = (id: string) =>
    setSet((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return [set, toggle] as const;
}

// ─── Blend (voting across N trials) ─────────────────────────────

export function BlendDialog({
  open,
  onClose,
  onSubmitted,
  runId,
  availableTrials,
  initialSelectedIds,
  nameOf,
  primaryMetric,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted?: () => void;
  runId: string;
  availableTrials: PickableTrial[];
  initialSelectedIds?: string[];
  nameOf: (id: string) => string;
  primaryMetric: string | null;
}) {
  const { t } = useTranslation('runs');
  const uid = useId();
  const qc = useQueryClient();
  const [selected, toggleSelected] = useToggleSet(initialSelectedIds, open);
  const [method, setMethod] = useState<string>('auto');
  const sourceIds = useMemo(() => Array.from(selected), [selected]);

  // Blend methods the server accepts for this run's task (classification:
  // hard / soft voting; regression: average only).
  const options = useQuery({
    queryKey: ['runs', runId, 'ensemble-options'],
    queryFn: () => runsApi.ensembleOptions(runId),
    enabled: open,
  });
  const task = options.data?.task;
  const serverMethods = options.data?.blend_methods ?? [];
  // `auto` omits the method and lets the server choose. A single server
  // method (regression) leaves nothing to choose, so no control is shown.
  const methodChoices =
    serverMethods.length > 1
      ? [
          { id: 'auto', label: t('trialActions.voting.auto') },
          ...serverMethods.map((m) => ({
            id: m.id,
            label:
              m.id === 'hard'
                ? t('trialActions.voting.hard')
                : m.id === 'soft'
                  ? t('trialActions.voting.soft')
                  : blendMethodText(t, m).label,
          })),
        ]
      : [];
  const sentMethod = methodChoices.some((m) => m.id === method) ? method : 'auto';

  const mut = useMutation({
    mutationFn: () =>
      runsApi.createEnsemble(runId, {
        kind: 'blend',
        trial_ids: sourceIds,
        // `auto`: the server picks soft when every model has probabilities.
        ...(sentMethod === 'auto' ? {} : { method: sentMethod }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      qc.invalidateQueries({ queryKey: ['runs', runId, 'ensemble-options'] });
      onClose();
      onSubmitted?.();
    },
  });

  const canSubmit = sourceIds.length >= 2 && !mut.isPending;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('trialActions.blendTitle')}
      description={
        task === 'classification'
          ? t('trialActions.blendDescription')
          : task
            ? t('trialActions.blendDescriptionAverage')
            : undefined
      }
      size="lg"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) mut.mutate();
        }}
      >
        <SourcePicker
          trials={availableTrials}
          selected={selected}
          onToggle={toggleSelected}
          primaryMetric={primaryMetric}
          nameOf={nameOf}
        />
        {methodChoices.length > 0 && (
          <div>
            <span id={`${uid}-voting`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">
              {t('trialActions.votingMethod')}
            </span>
            <div
              role="group"
              aria-labelledby={`${uid}-voting`}
              aria-describedby={`${uid}-voting-hint`}
              className="inline-flex w-full rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-0.5">
              {methodChoices.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  aria-pressed={sentMethod === m.id}
                  onClick={() => setMethod(m.id)}
                  className={`flex-1 px-3 py-1.5 rounded text-xs font-medium capitalize transition-colors ${
                    sentMethod === m.id
                      ? 'bg-ink-900 text-white dark:bg-white dark:text-ink-900'
                      : 'text-ink-600 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50'
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>
            <p id={`${uid}-voting-hint`} className="text-[11px] text-ink-500 dark:text-ink-400 mt-1">{t('trialActions.votingHint')}</p>
          </div>
        )}
        {mut.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{ensembleErrorMessage(t, mut.error)}</p>
        )}
        <DialogFooter
          onClose={onClose}
          submitting={mut.isPending}
          submitLabel={t('trialActions.blendSubmit')}
          disabled={!canSubmit}
        />
      </form>
    </Dialog>
  );
}

// ─── Stack (stacking with meta-learner) ─────────────────────────

export function StackDialog({
  open,
  onClose,
  onSubmitted,
  runId,
  availableTrials,
  initialSelectedIds,
  nameOf,
  primaryMetric,
}: {
  open: boolean;
  onClose: () => void;
  onSubmitted?: () => void;
  runId: string;
  availableTrials: PickableTrial[];
  initialSelectedIds?: string[];
  nameOf: (id: string) => string;
  primaryMetric: string | null;
}) {
  const { t } = useTranslation('runs');
  const uid = useId();
  const qc = useQueryClient();
  const [selected, toggleSelected] = useToggleSet(initialSelectedIds, open);
  const [meta, setMeta] = useState<string>('');
  const sourceIds = useMemo(() => Array.from(selected), [selected]);

  const mut = useMutation({
    mutationFn: () =>
      runsApi.createEnsemble(runId, {
        kind: 'stack',
        trial_ids: sourceIds,
        ...(meta ? { meta_learner: meta } : {}),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      qc.invalidateQueries({ queryKey: ['runs', runId, 'ensemble-options'] });
      onClose();
      onSubmitted?.();
    },
  });

  // Meta-learners the server accepts for this run's task.
  const options = useQuery({
    queryKey: ['runs', runId, 'ensemble-options'],
    queryFn: () => runsApi.ensembleOptions(runId),
    enabled: open,
  });
  const metaChoices = options.data?.meta_learners ?? [];

  const canSubmit = sourceIds.length >= 2 && !mut.isPending;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('trialActions.stackTitle')}
      description={t('trialActions.stackDescription')}
      size="lg"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) mut.mutate();
        }}
      >
        <SourcePicker
          trials={availableTrials}
          selected={selected}
          onToggle={toggleSelected}
          primaryMetric={primaryMetric}
          nameOf={nameOf}
        />
        <div>
          <label htmlFor={`${uid}-meta`} className="block text-xs text-ink-500 dark:text-ink-400 mb-1">{t('trialActions.metaLearner')}</label>
          <select
            id={`${uid}-meta`}
            aria-describedby={`${uid}-meta-hint`}
            className="input"
            value={meta}
            onChange={(e) => setMeta(e.target.value)}
          >
            <option value="">{t('trialActions.metaDefault')}</option>
            {metaChoices.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <p id={`${uid}-meta-hint`} className="text-[11px] text-ink-500 dark:text-ink-400 mt-1">
            {t('trialActions.metaHint')}
          </p>
        </div>
        {mut.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{ensembleErrorMessage(t, mut.error)}</p>
        )}
        <DialogFooter
          onClose={onClose}
          submitting={mut.isPending}
          submitLabel={t('trialActions.stackSubmit')}
          disabled={!canSubmit}
        />
      </form>
    </Dialog>
  );
}

// ─── Shared bits ────────────────────────────────────────────────

function DialogFooter({
  onClose,
  submitting,
  submitLabel,
  disabled,
}: {
  onClose: () => void;
  submitting: boolean;
  submitLabel: string;
  disabled?: boolean;
}) {
  const { t } = useTranslation('runs');
  return (
    <div className="flex items-center justify-end gap-2 pt-2">
      <button
        type="button"
        className="btn-secondary"
        onClick={onClose}
        data-dialog-close
      >
        {t('actions.cancel', { ns: 'common' })}
      </button>
      <button
        type="submit"
        className="btn-primary"
        disabled={submitting || disabled}
      >
        {submitting ? t('trialActions.submitting') : submitLabel}
      </button>
    </div>
  );
}
