/**
 * Create-experiment page — opinionated, single-screen, end-to-end.
 *
 * /workspaces/:wsId/projects/:projectId/experiments/new
 *
 * Sections (top to bottom):
 *   1. Identity & task — name, task pills (visual), description
 *   2. Data source — inline pick from existing CSVs + Upload button
 *      with column auto-detection of target
 *   3. Target column — populated from selected data source columns
 *   4. Run plan — Compare / Create / Setup with sensible defaults
 *   5. Advanced configuration — collapsible ExperimentConfigForm
 *
 * Sticky summary card at the bottom shows a live preview of what will
 * happen + the primary "Create & run" action that submits both
 * experimentsApi.create AND runsApi.submit, then routes to /runs/:id. The
 * created experiment is remembered, so a failed submit (plan limit, 5xx)
 * retries only the run instead of creating a second experiment.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { suggestionReasonText, taskLabelKey } from '@/components/dataQuality.helpers';
import {
  dataSourcesApi,
  describeApi,
  experimentsApi,
  runsApi,
  templatesApi,
} from '@/api/endpoints';
import { Sparkles } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { PageHeader } from '@/components/ui/PageHeader';
import { Button } from '@/components/ui/Button';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { ColumnPickerModal } from '@/components/ColumnPickerModal';
import type { DataSource, TaskType } from '@/api/types';
import { ExperimentConfigForm } from '@/components/ExperimentConfigForm';
import {
  applyDefaults,
  stripDefaults,
  type ParamValues,
} from '@/components/DynamicForm.helpers';
import { formatInteger } from '@/i18n/format';
import { ExperimentDesignerModal } from '@/components/ExperimentDesignerModal';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { RunEstimateCard } from '@/components/estimate/RunEstimateCard';
import { planLimitFromError } from '@/api/planLimit';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

// ─── Task definitions ─────────────────────────────────────────────

// Labels and descriptions live in the catalogue under
// `newExperiment.tasks.<value>.{label,description,inSentence}`.
interface TaskOption {
  value: TaskType;
  icon: React.ReactNode;
  needsTarget: boolean;
}

const TASKS: TaskOption[] = [
  {
    value: 'classification',
    icon: <ClassifyIcon />,
    needsTarget: true,
  },
  {
    value: 'regression',
    icon: <RegressIcon />,
    needsTarget: true,
  },
  {
    value: 'clustering',
    icon: <ClusterIcon />,
    needsTarget: false,
  },
  {
    value: 'anomaly',
    icon: <AnomalyIcon />,
    needsTarget: false,
  },
  {
    value: 'time_series',
    icon: <TimeSeriesIcon />,
    needsTarget: true,
  },
];

const TARGET_HINT_PATTERNS = [
  /^target$/i,
  /^label$/i,
  /^y$/i,
  /^class$/i,
  /^outcome$/i,
  /^churn$/i,
  /^purchase$/i,
  /^medv$/i,
  /^price$/i,
];

function autoDetectTarget(columns: string[] | undefined): string | null {
  if (!columns || columns.length === 0) return null;
  for (const pat of TARGET_HINT_PATTERNS) {
    const hit = columns.find((c) => pat.test(c));
    if (hit) return hit;
  }
  // Fallback: last column (sklearn convention)
  return columns[columns.length - 1] ?? null;
}

interface DataSourceConfig {
  rows?: number;
  size_bytes?: number;
  columns?: string[];
}

function getCfg(d: DataSource): DataSourceConfig {
  return (d.config ?? {}) as DataSourceConfig;
}

/** What is still missing before the launch button works (catalogue keys). */
function missingFields(name: string, needsTarget: boolean, target: string, dataSourceId: string) {
  const out: Array<'needName' | 'needSource' | 'needTarget'> = [];
  if (!name.trim()) out.push('needName');
  if (!dataSourceId) out.push('needSource');
  if (needsTarget && !target.trim()) out.push('needTarget');
  return out;
}

function isKnownTask(task: string | null | undefined): task is TaskType {
  return TASKS.some((x) => x.value === task);
}

// ─── Main page ────────────────────────────────────────────────────

export function NewExperiment() {
  const templateSelectId = useId();
  const { wsId = '', projectId = '' } = useParams<{
    wsId: string;
    projectId: string;
  }>();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { t } = useTranslation('experiments');
  const { t: tData } = useTranslation('data');
  const { canEdit, loading: roleLoading } = useProjectAccess(projectId);

  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });

  const csvs = useMemo(
    () => (dataSources.data ?? []).filter((d) => d.kind === 'csv_upload'),
    [dataSources.data],
  );
  // Training only reads CSV uploads (runs/dispatch.py); say so when others exist.
  const hiddenSources = (dataSources.data?.length ?? 0) - csvs.length;

  // ── State
  const [name, setName] = useState('');
  const [task, setTask] = useState<TaskType>('classification');
  const [target, setTarget] = useState('');
  const [columnPickerOpen, setColumnPickerOpen] = useState(false);
  // `?dataSource=` preselects the source (links from the data views).
  const [searchParams] = useSearchParams();
  const [dataSourceId, setDataSourceId] = useState<string>(searchParams.get('dataSource') ?? '');
  const [params, setParams] = useState<ParamValues>({});
  // Switching task drops the options set so far; say so instead of doing it silently.
  const [droppedOptions, setDroppedOptions] = useState(false);
  const [askAI, setAskAI] = useState(false);

  const taskCfg = TASKS.find((x) => x.value === task)!;
  const needsTarget = taskCfg.needsTarget;

  // Auto-pick the first CSV when the list loads.
  useEffect(() => {
    if (!dataSourceId && csvs.length > 0) {
      setDataSourceId(csvs[0].id);
    }
  }, [csvs, dataSourceId]);

  // Auto-detect target when data source / task changes.
  const selectedDS = csvs.find((d) => d.id === dataSourceId);
  const cols = selectedDS ? getCfg(selectedDS).columns : undefined;
  useEffect(() => {
    if (!needsTarget) return;
    if (target) return;
    const guess = autoDetectTarget(cols);
    if (guess) setTarget(guess);
  }, [cols, needsTarget, target]);

  // Deterministic task suggestion from the dataset profile. Pre-selects the
  // TASK only (never the target: DECISIONS.md:94), only when the suggestion
  // is backed by a known target, and only until the user picks a task
  // themselves. The reason is always shown. A target the user explicitly
  // picks is sent as `target_column` so classification/regression can be
  // suggested; the auto-detected guess above is never sent.
  const [pickedTarget, setPickedTarget] = useState<{ ds: string; col: string } | null>(null);
  const [touchedFor, setTouchedFor] = useState('');
  const [appliedKey, setAppliedKey] = useState('');
  const explicitTarget = pickedTarget?.ds === dataSourceId ? pickedTarget.col : '';
  const taskTouched = touchedFor === dataSourceId;
  const suggestionProfile = useQuery({
    // Same key/params as DataProfile's query when no target was picked, so
    // the two pages share one cached profile.
    queryKey: explicitTarget
      ? ['datasets', dataSourceId, 'profile', 'target', explicitTarget]
      : ['datasets', dataSourceId, 'profile'],
    queryFn: () =>
      dataSourcesApi.profile(dataSourceId, 25, explicitTarget ? explicitTarget : undefined),
    enabled: !!dataSourceId,
    staleTime: 60_000,
    retry: false,
  });
  const suggestion = suggestionProfile.data?.suggested_task ?? null;
  const suggestedTaskKey = suggestion?.task ? taskLabelKey(suggestion.task) : null;
  useEffect(() => {
    if (!suggestion?.task || !suggestion.target || taskTouched) return;
    const key = `${dataSourceId}|${explicitTarget}`;
    if (appliedKey === key) return;
    if (!isKnownTask(suggestion.task)) return;
    setTask(suggestion.task);
    setParams({});
    setAppliedKey(key);
  }, [suggestion, taskTouched, appliedKey, dataSourceId, explicitTarget]);

  function pickTarget(col: string) {
    setTarget(col);
    if (col) setPickedTarget({ ds: dataSourceId, col });
  }

  // Templates available for this task — let the user pre-fill from a saved
  // (setup_params, plan_params) bundle.
  const templates = useQuery({
    queryKey: ['workspaces', wsId, 'templates', task],
    queryFn: () => templatesApi.list(wsId!, task),
    enabled: !!wsId,
  });

  // Engine-driven schema for advanced config.
  const schema = useQuery({
    queryKey: ['describe', 'setup-params', task],
    queryFn: () => describeApi.setupParams(task),
    staleTime: 10 * 60 * 1000,
  });
  const seededParams = useMemo(() => {
    if (!schema.data) return params;
    return applyDefaults(schema.data, params);
  }, [schema.data, params]);

  // ── Submit: create experiment + start a run, in one go. If the run is
  // refused (plan limit, 5xx) the experiment already exists; keep it so the
  // retry submits only the run instead of creating a duplicate.
  const created = useRef<{ id: string; signature: string } | null>(null);
  const submit = useMutation({
    mutationFn: async () => {
      if (!schema.data) throw new Error(t('newExperiment.launch.schemaNotLoaded'));
      const body = {
        name: name.trim(),
        task,
        target: needsTarget ? target.trim() || null : null,
        setup_params: stripDefaults(schema.data, seededParams),
      };
      const signature = JSON.stringify(body);
      if (created.current && created.current.signature !== signature) {
        // The form changed after the failed attempt: drop the leftover one.
        const stale = created.current.id;
        created.current = null;
        await experimentsApi.remove(projectId, stale).catch(() => undefined);
      }
      if (!created.current) {
        const made = await experimentsApi.create(projectId, body);
        created.current = { id: made.id, signature };
      }
      const exp = created.current;
      // Running an experiment always means compare_models — the old "Run plan"
      // toggle (compare / setup / create / search) was redundant noise per
      // maintainer feedback (2026-05-15).
      const run = await runsApi.submit(exp.id, {
        plan: 'compare',
        plan_params: undefined,
        data_source_id: dataSourceId || null,
        target: body.target,
      });
      return { exp, run };
    },
    onSuccess: ({ run }) => {
      created.current = null;
      qc.invalidateQueries({ queryKey: ['experiments', projectId] });
      nav(`/runs/${run.id}`, { replace: true });
    },
  });

  const canSubmit =
    name.trim().length > 0 &&
    (!needsTarget || target.trim().length > 0) &&
    dataSourceId !== '' &&
    schema.data &&
    canEdit &&
    !submit.isPending;
  const missing = missingFields(name, needsTarget, target, dataSourceId);

  return (
    <div className="space-y-8">
      {/* ─── Hero ─────────────────────────────────────────────── */}
      <PageHeader
        title={t('newExperiment.title')}
        meta={t('newExperiment.subtitle')}
        secondary={[{ label: t('newExperiment.askAi'), icon: Sparkles, onClick: () => setAskAI(true), title: t('newExperiment.askAiTitle') }]}
      />

      {/* ═══ Optional — pre-fill from a saved template ═══════════ */}
      {templates.data && templates.data.items.length > 0 && (
        <section className="card">
          <div className="flex items-center gap-3">
            <label
              htmlFor={templateSelectId}
              className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400"
            >
              {t('newExperiment.templateLabel')}
            </label>
            <HelpTip id="studio.experimentTemplate" />
            <select
              id={templateSelectId}
              className="input flex-1 max-w-md"
              defaultValue=""
              onChange={(e) => {
                const tpl = templates.data?.items.find((x) => x.id === e.target.value);
                if (!tpl) return;
                setDroppedOptions(false);
                setParams(tpl.setup_params as ParamValues);
              }}
            >
              <option value="">{t('newExperiment.templatePlaceholder')}</option>
              {templates.data.items.map((tpl) => (
                <option key={tpl.id} value={tpl.id}>
                  {tpl.name}
                </option>
              ))}
            </select>
          </div>
          <p className="hint mt-2">
            {t('newExperiment.templateHint')}
          </p>
        </section>
      )}

      {/* ═══ STEP 1 — Identity & task ═══════════════════════════ */}
      <Section
        index="1"
        title={t('newExperiment.identity.title')}
        description={t('newExperiment.identity.description')}
      >
        <div className="space-y-5">
          <div>
            <HelpLabel htmlFor="name" help="analysis.newExpName">
              {t('newExperiment.identity.nameLabel')} <span className="text-danger-500">*</span>
            </HelpLabel>
            <input
              id="name"
              className="input max-w-md"
              maxLength={128}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('newExperiment.identity.namePlaceholder')}
              required
            />
          </div>

          <div>
            <div className="field mb-2">
              <WithHelp id="studio.task">{t('newExperiment.identity.taskLabel')}</WithHelp>
            </div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {TASKS.map((opt) => (
                <TaskPill
                  key={opt.value}
                  task={opt}
                  selected={task === opt.value}
                  onClick={() => {
                    setDroppedOptions(Object.keys(params).length > 0 && opt.value !== task);
                    setTask(opt.value);
                    setParams({});
                    setTouchedFor(dataSourceId);
                  }}
                />
              ))}
            </div>
            {droppedOptions && (
              <p role="status" data-testid="options-dropped" className="hint mt-2">
                {t('newExperiment.optionsDropped')}
              </p>
            )}
            {suggestion && (
              <p data-testid="task-suggestion" className="hint mt-2">
                {suggestion.task && suggestion.target ? (
                  <>
                    <Trans
                      t={t}
                      i18nKey={
                        task !== suggestion.task
                          ? 'newExperiment.suggestion.suggestedOther'
                          : 'newExperiment.suggestion.suggested'
                      }
                      values={{
                        task: suggestedTaskKey
                          ? t(suggestedTaskKey, { ns: 'data' })
                          : suggestion.task,
                      }}
                      components={{ strong: <strong /> }}
                    />{' '}
                  </>
                ) : suggestion.task ? (
                  <>{t('newExperiment.suggestion.notPreselected')} </>
                ) : (
                  <>{t('newExperiment.suggestion.noTask')} </>
                )}
                {suggestionReasonText(
                  { ...suggestion, reason_code: suggestion.reason_code ?? undefined },
                  tData,
                )}
              </p>
            )}
          </div>
        </div>
      </Section>

      {/* ═══ STEP 2 — Data source ═══════════════════════════════ */}
      <Section
        index="2"
        title={t('newExperiment.data.title')}
        description={t('newExperiment.data.description')}
      >
        {dataSources.isLoading && (
          <div className="text-sm text-ink-500 dark:text-ink-400">{t('newExperiment.data.loading')}</div>
        )}

        {csvs.length === 0 && !dataSources.isLoading && (
          <div className="rounded-xl bg-ink-50 dark:bg-ink-950 border border-dashed border-ink-300 dark:border-ink-700 px-6 py-10 text-center">
            <div className="mx-auto h-10 w-10 rounded-lg bg-white dark:bg-ink-900 text-ink-500 dark:text-ink-400 flex items-center justify-center mb-3 border border-ink-200 dark:border-ink-800">
              <DataIcon />
            </div>
            <p className="text-sm font-medium text-ink-900 dark:text-ink-50">
              {t('newExperiment.data.emptyTitle')}
            </p>
            <p className="text-xs text-ink-500 dark:text-ink-400 mt-1 max-w-sm mx-auto">
              {t('newExperiment.data.emptyBody')}
            </p>
            <Link
              to={`/workspaces/${wsId}`}
              className="btn-primary mt-4"
            >
              {t('newExperiment.data.uploadCta')}
            </Link>
          </div>
        )}

        {hiddenSources > 0 && (
          <p data-testid="hidden-sources" className="hint mb-3">
            {t('newExperiment.data.hiddenSources', { count: hiddenSources })}
          </p>
        )}

        {csvs.length > 0 && (
          <>
            <div className="grid gap-2 md:grid-cols-2">
              {csvs.map((d) => (
                <DataSourceCard
                  key={d.id}
                  ds={d}
                  selected={dataSourceId === d.id}
                  onSelect={() => setDataSourceId(d.id)}
                  wsId={wsId}
                />
              ))}
            </div>

            {needsTarget && selectedDS && (
              <div className="mt-5 pt-5 border-t border-ink-100 dark:border-ink-800">
                <WithHelp id="terms.target">
                  <label className="field" htmlFor="target">
                    {t('newExperiment.data.targetLabel')} <span className="text-danger-500">*</span>
                  </label>
                </WithHelp>
                <div className="flex items-center gap-2 max-w-md">
                  {cols && cols.length > 0 ? (
                    <select
                      id="target"
                      className="input flex-1"
                      value={target}
                      onChange={(e) => pickTarget(e.target.value)}
                    >
                      <option value="">{t('newExperiment.data.targetPlaceholder')}</option>
                      {cols.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id="target"
                      className="input flex-1"
                      value={target}
                      onChange={(e) => pickTarget(e.target.value)}
                      placeholder={t('newExperiment.data.targetInputPlaceholder')}
                    />
                  )}
                  <button
                    type="button"
                    className="btn-secondary whitespace-nowrap"
                    onClick={() => setColumnPickerOpen(true)}
                    disabled={!selectedDS}
                  >
                    {t('newExperiment.data.chooseFromData')}
                  </button>
                </div>
                <p className="hint mt-1.5">
                  {target && cols?.includes(target)
                    ? t('newExperiment.data.targetAutoHint')
                    : t('newExperiment.data.targetHint', {
                        name: selectedDS.name,
                        count: cols?.length ?? 0,
                      })}
                </p>
                <ColumnPickerModal
                  open={columnPickerOpen}
                  onClose={() => setColumnPickerOpen(false)}
                  dataSourceId={selectedDS.id}
                  dataSourceName={selectedDS.name}
                  selected={target}
                  onSelect={(col) => {
                    pickTarget(col);
                    setColumnPickerOpen(false);
                  }}
                />
              </div>
            )}
          </>
        )}
      </Section>

      {/* ═══ STEP 3 — Configuration ═════════════════════════════ */}
      <Section
        index="3"
        title={t('newExperiment.config.title')}
        description={t('newExperiment.config.description')}
      >
        {schema.isLoading && (
          <p className="text-sm text-ink-500 dark:text-ink-400">{t('newExperiment.config.loading')}</p>
        )}
        {schema.error && (
          <div role="alert" className="flex flex-wrap items-center gap-3">
            <ErrorBanner error={schema.error} />
            <Button onClick={() => void schema.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
          </div>
        )}
        {schema.data && (
          <ExperimentConfigForm
            schema={schema.data}
            values={seededParams}
            onChange={setParams}
            disabled={submit.isPending}
            rowCount={selectedDS ? getCfg(selectedDS).rows : undefined}
            columns={cols?.filter((c) => c !== target)}
          />
        )}
      </Section>

      {/* Time and cost before launching, from this workspace's finished runs. */}
      {selectedDS ? (
        <RunEstimateCard
          workspaceId={wsId}
          task={task}
          rows={getCfg(selectedDS).rows}
          cols={getCfg(selectedDS).columns?.length}
        />
      ) : null}

      {/* ═══ Final CTA — in-flow, prominent ═════════════════════ */}
      <section className="rounded-xl bg-ink-900 dark:bg-white text-white dark:text-ink-900 p-6 shadow-soft-3">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-white dark:text-ink-900">
              {t('newExperiment.launch.title')}
            </h2>
            <p className="mt-1 text-sm text-ink-300 dark:text-ink-600">
              {!roleLoading && !canEdit
                ? t('newExperiment.launch.viewerOnly')
                : missing.length > 0
                  ? t('newExperiment.launch.missing', {
                      items: missing.map((k) => t(`newExperiment.launch.${k}Item`)).join(', '),
                    })
                  : !schema.data
                    ? t('newExperiment.launch.loadingSchema')
                    : null}
              {canSubmit
                ? t(
                    needsTarget
                      ? selectedDS
                        ? 'newExperiment.launch.summaryTargetSource'
                        : 'newExperiment.launch.summaryTarget'
                      : selectedDS
                        ? 'newExperiment.launch.summarySource'
                        : 'newExperiment.launch.summary',
                    {
                      name: name.trim(),
                      task: t(`newExperiment.tasks.${taskCfg.value}.inSentence`),
                      target,
                      dataset: selectedDS?.name ?? '',
                    },
                  )
                : null}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Link
              to={`/workspaces/${wsId}/projects/${projectId}`}
              className="btn-ghost text-white/70 hover:text-white hover:bg-white/10 dark:text-ink-600 dark:hover:bg-ink-100 dark:hover:text-ink-900"
            >
              {t('actions.cancel', { ns: 'common' })}
            </Link>
            <button
              type="button"
              className="inline-flex items-center justify-center gap-2 rounded-md bg-white text-ink-900 hover:bg-ink-100 dark:bg-ink-900 dark:text-white dark:hover:bg-ink-800 px-4 py-2 text-sm font-semibold transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              onClick={() => submit.mutate()}
              disabled={!canSubmit}
            >
              {submit.isPending ? t('newExperiment.launch.submitting') : t('newExperiment.launch.submit')}
              <ArrowRightIcon />
            </button>
          </div>
        </div>
        {submit.error &&
          (planLimitFromError(submit.error) ? (
            <PlanLimitNotice error={submit.error} workspaceId={wsId} className="mt-3" />
          ) : (
            <p className="mt-3 text-xs text-danger-500 bg-danger-500/15 rounded-md px-3 py-2">
              {errorMessage(submit.error)}
            </p>
          ))}
      </section>

      <ExperimentDesignerModal
        workspaceId={wsId}
        open={askAI}
        onClose={() => setAskAI(false)}
      />
    </div>
  );
}

// ─── Section wrapper ──────────────────────────────────────────────

function Section({
  index,
  title,
  description,
  children,
  collapsible,
  open,
  onToggle,
}: {
  index: string;
  title: string;
  description: string;
  children: React.ReactNode;
  collapsible?: boolean;
  open?: boolean;
  onToggle?: () => void;
}) {
  return (
    <section className="rounded-xl bg-white dark:bg-ink-900 border border-ink-200 dark:border-ink-800 shadow-soft-1 overflow-hidden">
      <header
        className={`flex items-start gap-4 px-6 py-4 ${
          collapsible
            ? 'cursor-pointer select-none hover:bg-ink-50 dark:hover:bg-ink-800/40 transition-colors'
            : ''
        }`}
        onClick={collapsible ? onToggle : undefined}
        role={collapsible ? 'button' : undefined}
        aria-expanded={collapsible ? open : undefined}
      >
        <span className="h-7 w-7 rounded-full bg-ink-100 dark:bg-ink-800 text-ink-700 dark:text-ink-300 text-xs font-semibold flex items-center justify-center shrink-0 mt-0.5">
          {index}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
            {title}
          </h2>
          <p className="text-sm text-ink-500 dark:text-ink-400 mt-0.5">{description}</p>
        </div>
        {collapsible && (
          <span
            className={`text-ink-500 dark:text-ink-400 mt-1 transition-transform ${open ? 'rotate-90' : ''}`}
          >
            <ChevronRightIcon />
          </span>
        )}
      </header>
      {(!collapsible || open) && (
        <div className="px-6 pb-6 pt-2 border-t border-ink-100 dark:border-ink-800">
          {children}
        </div>
      )}
    </section>
  );
}

// ─── Task pill ────────────────────────────────────────────────────

function TaskPill({
  task,
  selected,
  onClick,
}: {
  task: TaskOption;
  selected: boolean;
  onClick: () => void;
}) {
  const { t } = useTranslation('experiments');
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      className={`text-left rounded-lg p-3 border-2 transition-all ${
        selected
          ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10'
          : 'border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 hover:border-ink-300 dark:hover:border-ink-700'
      }`}
    >
      <div className="flex items-start gap-3">
        <span
          className={`h-8 w-8 rounded-md flex items-center justify-center shrink-0 ${
            selected
              ? 'bg-accent-500 text-white'
              : 'bg-ink-100 dark:bg-ink-800 text-ink-600 dark:text-ink-400'
          }`}
        >
          {task.icon}
        </span>
        <div className="min-w-0">
          {/* Label always sharp — accent-700 looked washed out against
              the pale accent-50 selected background. */}
          <div className="text-sm font-semibold text-ink-900 dark:text-ink-50">
            {t(`newExperiment.tasks.${task.value}.label`)}
          </div>
          <div className="text-xs text-ink-500 dark:text-ink-400 mt-0.5">
            {t(`newExperiment.tasks.${task.value}.description`)}
          </div>
        </div>
      </div>
    </button>
  );
}

// ─── Data source card ────────────────────────────────────────────

function DataSourceCard({
  ds,
  selected,
  onSelect,
  wsId,
}: {
  ds: DataSource;
  selected: boolean;
  onSelect: () => void;
  wsId: string;
}) {
  const { t } = useTranslation('experiments');
  const { projectId = '' } = useParams<{ projectId: string }>();
  const cfg = getCfg(ds);
  // Use a div + role="button" so we can nest a real <Link> for the
  // Explore action without violating the no-button-in-button rule.
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect();
        }
      }}
      className={`group relative text-left rounded-lg p-3 border-2 transition-all cursor-pointer ${
        selected
          ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10'
          : 'border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 hover:border-ink-300 dark:hover:border-ink-700'
      }`}
    >
      <div className="flex items-start gap-3">
        <span
          className={`h-8 w-8 rounded-md flex items-center justify-center shrink-0 ${
            selected
              ? 'bg-accent-500 text-white'
              : 'bg-ink-100 dark:bg-ink-800 text-ink-600 dark:text-ink-400'
          }`}
        >
          <DataIcon />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold text-ink-900 dark:text-ink-50 truncate">
            {ds.name}
          </div>
          <div className="text-xs text-ink-500 dark:text-ink-400 mt-0.5 tabular-nums">
            {cfg.rows != null && (
              <>{t('newExperiment.data.rows', { count: cfg.rows, rows: formatInteger(cfg.rows) })} · </>
            )}
            {cfg.columns?.length != null && (
              <>{t('newExperiment.data.cols', { count: cfg.columns.length })}</>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          {wsId && (
            <Link
              to={`/workspaces/${wsId}/datasets/${ds.id}/profile?project=${projectId}`}
              onClick={(e) => e.stopPropagation()}
              onKeyDown={(e) => e.stopPropagation()}
              className="text-[11px] text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50 px-1.5 py-0.5 rounded hover:bg-ink-100 dark:hover:bg-ink-800 opacity-0 group-hover:opacity-100 focus:opacity-100 [@media(hover:none)]:opacity-100 transition-opacity"
              title={t('newExperiment.data.exploreTitle')}
            >
              {t('newExperiment.data.explore')}
            </Link>
          )}
          {selected && (
            <span className="text-accent-600 dark:text-accent-400">
              <CheckIcon />
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Icons ────────────────────────────────────────────────────────

const sx = {
  width: '14',
  height: '14',
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: '2',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};
const lg = { ...sx, width: '18', height: '18' };

function ClassifyIcon() {
  return (
    <svg {...lg}>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <rect x="14" y="14" width="7" height="7" rx="1" />
    </svg>
  );
}
function RegressIcon() {
  return (
    <svg {...lg}>
      <path d="M3 17l4-7 5 4 5-9 4 7" />
    </svg>
  );
}
function ClusterIcon() {
  return (
    <svg {...lg}>
      <circle cx="6" cy="6" r="2" />
      <circle cx="18" cy="6" r="2" />
      <circle cx="6" cy="18" r="2" />
      <circle cx="18" cy="18" r="2" />
      <circle cx="12" cy="12" r="2" />
    </svg>
  );
}
function AnomalyIcon() {
  return (
    <svg {...lg}>
      <path d="M12 9v4 M12 17h.01" />
      <circle cx="12" cy="12" r="9" />
    </svg>
  );
}
function TimeSeriesIcon() {
  return (
    <svg {...lg}>
      <path d="M3 12h3l2-7 4 14 2-7h7" />
    </svg>
  );
}
function DataIcon() {
  return (
    <svg {...sx}>
      <ellipse cx="12" cy="5" rx="9" ry="3" />
      <path d="M3 5v14a9 3 0 0 0 18 0V5" />
      <path d="M3 12a9 3 0 0 0 18 0" />
    </svg>
  );
}
function CheckIcon() {
  return (
    <svg {...sx}>
      <path d="M20 6L9 17l-5-5" />
    </svg>
  );
}
function ChevronRightIcon() {
  return (
    <svg {...sx}>
      <path d="m9 18 6-6-6-6" />
    </svg>
  );
}
function ArrowRightIcon() {
  return (
    <svg {...sx}>
      <path d="M5 12h14 M12 5l7 7-7 7" />
    </svg>
  );
}
