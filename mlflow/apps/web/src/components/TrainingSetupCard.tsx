/**
 * How a run was trained, read-only: dataset and version, target, pipeline
 * steps, models, validation, seed, duration. From here the same training can
 * be started again, or the exact pipeline version opened.
 */
import { useId, useMemo, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { RotateCcw, Workflow } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, datasetsApi, pipelineSpecsApi, pipelineStepsApi, runsApi } from '@/api/endpoints';
import type { PipelineSpecStep, Run, RunPlan, StepCard } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { useOpText } from '@/components/useOpText';
import { Button } from '@/components/ui/Button';
import { buttonClass } from '@/components/ui/buttonStyles';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { EMPTY_VALUE, formatDateTime, formatDuration, formatInteger, formatNumber } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { useRunLinks } from '@/nav/runLinks';
import { isRunPending, type RunResultsData } from '@/pages/useRunResults';

interface Snapshot {
  plan?: string;
  model_id?: string | null;
  plan_params?: Record<string, unknown> | null;
  setup_params?: Record<string, unknown> | null;
  sklearn_dataset?: string | null;
  data_inline?: Record<string, unknown>[] | null;
  data_inline_rows?: number;
  data_source_id?: string | null;
  target?: string | null;
  task?: string;
  triggered_by?: string;
  pipeline_spec_steps?: PipelineSpecStep[];
}

const STRATEGIES = [
  'stratifiedkfold',
  'kfold',
  'groupkfold',
  'stratifiedgroupkfold',
  'time_holdout',
] as const;

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-x-4 gap-y-0.5 px-4 py-2.5 sm:grid-cols-[170px_minmax(0,1fr)]">
      <dt className="text-[12.5px] text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="min-w-0 break-words text-[13px] text-ink-900 dark:text-ink-50">{children}</dd>
    </div>
  );
}

const LINK = 'text-accent-600 hover:underline dark:text-accent-400';

/** Starts the run's training again with exactly its settings. */
function trainAgain(run: Run): Promise<Run> {
  const snap = (run.snapshot ?? {}) as Snapshot;
  const source = {
    data_source_id: snap.data_source_id ?? undefined,
    sklearn_dataset: snap.sklearn_dataset ?? undefined,
    data_inline: snap.data_inline ?? undefined,
  };
  if (run.pipeline_spec_id) return pipelineSpecsApi.execute(run.pipeline_spec_id, source);
  return runsApi.submit(run.experiment_id, {
    plan: (snap.plan ?? 'compare') as RunPlan,
    model_id: snap.model_id ?? undefined,
    plan_params: snap.plan_params ?? undefined,
    target: snap.target ?? undefined,
    ...source,
  });
}

export function TrainingSetupCard({ data }: { data: RunResultsData }) {
  const { t } = useTranslation('runs');
  const headingId = useId();
  const nav = useNavigate();
  const qc = useQueryClient();
  const links = useRunLinks();
  const { specId } = useParams<{ specId: string }>();
  const { run, experiment, spec, items, nameOf, task, primary, engineMetric, trainAgainPath } = data;
  const r = run.data;
  const snap = (r?.snapshot ?? {}) as Snapshot;
  const setup = snap.setup_params ?? {};
  const pending = isRunPending(r?.status);
  const { canEdit } = useProjectAccess(r?.project_id);
  const [asking, setAsking] = useState(false);

  const sourceId = snap.data_source_id ?? null;
  const dataset = useQuery({
    queryKey: ['data-source', sourceId],
    queryFn: () => dataSourcesApi.get(sourceId!),
    enabled: !!sourceId,
    retry: false,
  });
  const versions = useQuery({
    queryKey: ['datasets', 'for-source', sourceId],
    queryFn: () => datasetsApi.list(sourceId!),
    enabled: !!sourceId,
    retry: false,
  });
  // The newest version there was when the run started.
  const started = r?.started_at ?? r?.created_at ?? '';
  const version = [...(versions.data ?? [])]
    .filter((v) => !v.created_at || !started || v.created_at <= started)
    .sort((a, b) => b.version - a.version)[0]?.version;

  const steps = useMemo(
    () => (snap.pipeline_spec_steps ?? []).filter((s) => s.enabled !== false),
    [snap.pipeline_spec_steps],
  );
  const catalog = useQuery({
    queryKey: ['pipeline-steps-catalog'],
    queryFn: () => pipelineStepsApi.catalog(),
    enabled: steps.length > 0,
    staleTime: 10 * 60 * 1000,
  });
  const catalogById = useMemo(
    () => new Map<string, StepCard>((catalog.data ?? []).map((c) => [c.id, c])),
    [catalog.data],
  );
  const text = useOpText(catalogById);

  const again = useMutation({
    mutationFn: () => trainAgain(r!),
    onSuccess: (created) => {
      setAsking(false);
      if (r?.project_id) {
        void qc.invalidateQueries({ queryKey: ['project-runs', r.project_id] });
      }
      void qc.invalidateQueries({ queryKey: ['runs', 'for-experiment'] });
      nav(links.training(created.id));
    },
  });

  if (!r) return null;

  const base = `/workspaces/${r.workspace_id}/projects/${r.project_id}`;
  // In the pipeline, on the very version that trained it: nothing to open.
  const sameVersion = links.embedded && specId === r.pipeline_spec_id;
  const models = items.filter((x) => !x.is_baseline);
  const fold = typeof setup.fold === 'number' ? setup.fold : null;
  const strategy = STRATEGIES.find((s) => s === setup.fold_strategy) ?? null;
  const groups = typeof setup.fold_groups === 'string' ? setup.fold_groups : null;
  const timeColumn =
    strategy === 'time_holdout' && typeof setup.time_column === 'string' ? setup.time_column : null;
  const trainSize = typeof setup.train_size === 'number' ? setup.train_size : null;
  const horizon = typeof setup.fh === 'number' ? setup.fh : null;
  const validation = [
    horizon !== null ? t('trainingSetup.horizon', { n: formatInteger(horizon) }) : null,
    fold !== null ? t('trainingSetup.folds', { count: fold, n: formatInteger(fold) }) : null,
    strategy ? t(`validation.strategies.${strategy}`, { ns: 'experiments' }) : null,
    groups ? t('trainingSetup.groups', { column: groups }) : null,
    timeColumn ? t('trainingSetup.timeColumn', { column: timeColumn }) : null,
    trainSize !== null ? t('trainingSetup.trainSize', { percent: formatNumber(trainSize * 100) }) : null,
  ].filter(Boolean);
  const seed = setup.session_id;
  const metric = r.ranked_by ?? primary ?? engineMetric;

  return (
    <section
      aria-labelledby={headingId}
      data-testid="training-setup"
      className="overflow-hidden rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900"
    >
      <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-[#f1f1f3] px-4 py-3 dark:border-ink-800">
        <div className="min-w-0">
          <h2 id={headingId} className="text-sm font-semibold text-ink-900 dark:text-ink-50">
            {pending ? t('trainingSetup.titlePending') : t('trainingSetup.title')}
          </h2>
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('trainingSetup.lead')}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {trainAgainPath && !sameVersion && (
            <Link to={`${trainAgainPath}?step=columns`} className={buttonClass('secondary')}>
              <Workflow aria-hidden className="h-4 w-4 shrink-0" />
              {r.pipeline_spec_version != null
                ? t('trainingSetup.openVersion', { version: r.pipeline_spec_version })
                : t('trainingSetup.openPipeline')}
            </Link>
          )}
          {canEdit && !pending && (
            <Button variant={links.embedded ? 'secondary' : 'primary'} icon={RotateCcw} onClick={() => setAsking(true)}>
              {t('trainingSetup.trainAgain')}
            </Button>
          )}
        </div>
      </header>
      <dl className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
        <Row label={t('trainingSetup.dataset')}>
          {sourceId ? (
            <>
              <Link
                to={
                  links.dataset ?? `/workspaces/${r.workspace_id}/datasets/${sourceId}/profile?project=${r.project_id}`
                }
                className={LINK}
              >
                {dataset.data?.name ?? (dataset.isError ? t('trainingSetup.datasetGone') : sourceId.slice(0, 8))}
              </Link>
              {version !== undefined && (
                <span className="text-ink-500 dark:text-ink-400">
                  {' · '}
                  {t('trainingSetup.datasetVersion', { version })}
                </span>
              )}
            </>
          ) : (
            (snap.sklearn_dataset ??
            (snap.data_inline_rows
              ? t('trainingSetup.inline', { count: snap.data_inline_rows, n: formatInteger(snap.data_inline_rows) })
              : EMPTY_VALUE))
          )}
        </Row>
        <Row label={t('trainingSetup.target')}>
          {snap.target ?? experiment.data?.target ?? t('trainingSetup.noTarget')}
          {task && (
            <span className="text-ink-500 dark:text-ink-400">
              {' · '}
              {t(`taskType.${task}`, { defaultValue: task })}
            </span>
          )}
        </Row>
        {(spec.data || experiment.data) && (
          <Row label={t('trainingSetup.pipeline')}>
            {spec.data && trainAgainPath ? (
              <Link to={`${trainAgainPath}?step=columns`} className={LINK}>
                {r.pipeline_spec_version != null
                  ? t('runPage.pipelineVersion', {
                      name: displayExperimentName(spec.data.name),
                      version: r.pipeline_spec_version,
                    })
                  : displayExperimentName(spec.data.name)}
              </Link>
            ) : (
              <Link to={`${base}/experiments/${r.experiment_id}`} className={LINK}>
                {experiment.data ? displayExperimentName(experiment.data.name) : r.experiment_id.slice(0, 8)}
              </Link>
            )}
          </Row>
        )}
        <Row label={t('trainingSetup.steps')}>
          {steps.length === 0 ? (
            <span className="text-ink-500 dark:text-ink-400">{t('trainingSetup.noSteps')}</span>
          ) : (
            <ol className="space-y-1">
              {steps.map((s, i) => (
                <li key={s.id}>
                  <span className="font-medium">
                    {i + 1}. {text.name(s)}
                  </span>
                  {s.columns.length > 0 && (
                    <span className="text-ink-500 dark:text-ink-400"> · {s.columns.join(', ')}</span>
                  )}
                </li>
              ))}
            </ol>
          )}
        </Row>
        <Row label={t('trainingSetup.models')}>
          {models.length > 0
            ? models.map((m) => nameOf(m)).join(', ')
            : (snap.model_id ?? t('trainingSetup.modelsPending'))}
        </Row>
        <Row label={t('trainingSetup.validation')}>
          {validation.length > 0 ? validation.join(' · ') : t('trainingSetup.defaults')}
        </Row>
        {metric && <Row label={t('trainingSetup.metric')}>{metric}</Row>}
        <Row label={t('trainingSetup.seed')}>
          {typeof seed === 'number' || typeof seed === 'string' ? String(seed) : t('trainingSetup.defaults')}
        </Row>
        <Row label={t('trainingSetup.when')}>
          {formatDateTime(started)}
          {r.duration_ms != null && (
            <span className="text-ink-500 dark:text-ink-400">
              {' · '}
              {t('trainingSetup.took', { duration: formatDuration(r.duration_ms) })}
            </span>
          )}
        </Row>
      </dl>
      <ConfirmDialog
        open={asking}
        danger={false}
        title={t('trainingSetup.confirmTitle')}
        body={t('trainingSetup.confirmBody')}
        confirmLabel={t('trainingSetup.trainAgain')}
        pending={again.isPending}
        error={again.error ? errorMessage(again.error) : undefined}
        onConfirm={() => again.mutate()}
        onClose={() => {
          setAsking(false);
          again.reset();
        }}
      />
    </section>
  );
}
