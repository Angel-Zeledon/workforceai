/**
 * /workspaces/:wsId/projects/:projectId/pipeline-studio — list of this
 * project's `PipelineSpec` families (latest version each) + a "New
 * pipeline" creation dialog.
 *
 * Users can have multiple independent pipelines against the same
 * dataset (PORPUSE.md §3) — this list (plus the family version switcher
 * inside the editor itself) is the "list/switch between them" surface
 * the sub-project brief calls for.
 */

import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  dataSourcesApi,
  datasetsApi,
  experimentsApi,
  pipelineSpecsApi,
  runsApi,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import {
  DeleteDialog,
  DuplicateDialog,
  SaveTemplateDialog,
  TemplatesGallery,
} from '@/components/PipelineManagement';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Select } from '@/components/ui/Select';
import { Copy, LayoutTemplate, Plus, Trash2, Workflow } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { AddDataDialog } from '@/components/AddDataDialog';
import { TrainingSetDialog } from '@/components/featstore/TrainingSetDialog';
import { CopilotBox } from '@/components/CopilotBox';
import type { AppliedProposal } from '@/components/CopilotBox.helpers';
import { copilotApi } from '@/api/copilot';
import type { PipelineSpecRead, ProjectRunItem, TaskType } from '@/api/types';
import type { GalleryCreated } from '@/api/endpoints';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { PageHeader } from '@/components/ui/PageHeader';
import { formatDate, formatDecimal } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { useRunLabels } from '@/components/runLabels';
import { WithHelp } from '@/components/ui/HelpTip';
import { PageTour } from '@/components/onboarding/PageTour';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

interface TaskOption {
  value: TaskType;
  label: `list.taskOptions.${TaskType}`;
  needsTarget: boolean;
}

// Time series needs a target: the column (series) to forecast.
const TASK_OPTIONS: TaskOption[] = [
  { value: 'classification', label: 'list.taskOptions.classification', needsTarget: true },
  { value: 'regression', label: 'list.taskOptions.regression', needsTarget: true },
  { value: 'clustering', label: 'list.taskOptions.clustering', needsTarget: false },
  { value: 'anomaly', label: 'list.taskOptions.anomaly', needsTarget: false },
  { value: 'time_series', label: 'list.taskOptions.time_series', needsTarget: true },
];

/** Longest pipeline name the API accepts. */
const PIPELINE_NAME_MAX = 100;

export function PipelineStudioList() {
  const { wsId = '', projectId = '' } = useParams<{ wsId: string; projectId: string }>();
  const { t } = useTranslation('studio');
  const nav = useNavigate();
  const qc = useQueryClient();

  const specs = useQuery({
    queryKey: ['pipeline-specs', projectId],
    queryFn: () => pipelineSpecsApi.listForProject(projectId),
    enabled: !!projectId,
  });
  // PipelineSpecResponse doesn't carry `task` — it lives on the backing
  // Experiment. Join it in for the list's task pill.
  const experiments = useQuery({
    queryKey: ['experiments', projectId],
    queryFn: () => experimentsApi.list(projectId),
    enabled: !!projectId,
  });
  const taskByExperimentId = useMemo(() => {
    const m = new Map<string, TaskType>();
    for (const e of experiments.data ?? []) m.set(e.id, e.task);
    return m;
  }, [experiments.data]);

  // What each pipeline last did: the newest run of its experiment and how many there are.
  const runsList = useQuery({
    queryKey: ['project-runs', projectId, 'summary'],
    queryFn: () => runsApi.listForProject(projectId, { limit: 100 }),
    enabled: !!projectId,
    refetchInterval: (q) =>
      (q.state.data?.items ?? []).some((r) => r.status === 'queued' || r.status === 'running') ? 5000 : false,
  });
  const { bestName, metricName } = useRunLabels();
  const runSummary = useMemo(() => {
    const m = new Map<string, { count: number; latest: ProjectRunItem }>();
    for (const r of [...(runsList.data?.items ?? [])].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
      const cur = m.get(r.experiment_id);
      m.set(r.experiment_id, { count: (cur?.count ?? 0) + 1, latest: r });
    }
    return m;
  }, [runsList.data]);
  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const noData = !!dataSources.data && dataSources.data.length === 0;

  const [createOpen, setCreateOpen] = useState(false);
  const [listPage, setListPage] = useState(0);
  const [duplicating, setDuplicating] = useState<PipelineSpecRead | null>(null);
  const [templating, setTemplating] = useState<PipelineSpecRead | null>(null);
  const [deleting, setDeleting] = useState<PipelineSpecRead | null>(null);

  return (
    <div className="space-y-8">
      <PageHeader
        title={<WithHelp id="terms.recipe">{t('list.title')}</WithHelp>}
        meta={t('list.subtitle')}
        primary={{
          label: t('list.new'),
          icon: Plus,
          menu: [
            { label: t('list.newPipeline'), onSelect: () => setCreateOpen(true) },
            {
              label: t('list.quickTrain'),
              to: `/workspaces/${wsId}/projects/${projectId}/experiments/new`,
            },
          ],
        }}
      />
      <PageTour id="studio" />

      {specs.isLoading && <div className="card text-sm text-ink-500 dark:text-ink-400">{t('states.loading', { ns: 'common' })}</div>}
      {specs.error && (
        <div className="card text-sm text-danger-600">{errorMessage(specs.error)}</div>
      )}

      {specs.data && specs.data.length === 0 && (
        <EmptyState
          icon={Workflow}
          title={t('list.emptyTitle')}
          description={t('list.emptyBody')}
          extra={<EmptyNext wsId={wsId} />}
          action={{ label: t('list.emptyCta'), icon: Plus, onClick: () => setCreateOpen(true) }}
          nextStep={
            noData
              ? { label: t('list.emptyNextData'), to: `/workspaces/${wsId}/datasets?project=${projectId}` }
              : { label: t('list.emptyNextStep'), to: `/workspaces/${wsId}/projects/${projectId}/runs` }
          }
        />
      )}

      {specs.data && specs.data.length > 0 && (
        <Card className="overflow-hidden">
          <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
            {paginate(specs.data, clampPage(listPage, specs.data.length)).map((spec) => (
              <li
                key={spec.id}
                className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-3 hover:bg-ink-50 dark:hover:bg-ink-950/40"
              >
                <Link
                  // Opens where the work stands, not where it was left last time.
                  to={`/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${spec.id}?step=${
                    runSummary.get(spec.experiment_id)?.latest.status === 'succeeded' ? 'results' : 'train'
                  }`}
                  className="flex min-w-0 flex-1 items-center gap-3"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-ink-100 text-ink-500 dark:text-ink-400 dark:bg-ink-800">
                    <Workflow className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-ink-900 dark:text-ink-50">
                      {displayExperimentName(spec.name)}
                    </p>
                    <p className="mt-0.5 truncate text-xs text-ink-500 dark:text-ink-400">
                      {taskByExperimentId.get(spec.experiment_id) && (
                        <span className="pill-neutral mr-1.5">
                          {t(`tasks.${taskByExperimentId.get(spec.experiment_id)!}`)}
                        </span>
                      )}
                      {t('list.steps', { count: spec.steps.length })}
                    </p>
                    <p data-testid="pipeline-run-state" className="mt-0.5 truncate text-xs text-ink-500 dark:text-ink-400">
                      {(() => {
                        const s = runSummary.get(spec.experiment_id);
                        if (!s) return runsList.data ? t('list.neverTrained') : '';
                        const { latest, count } = s;
                        if (latest.status === 'queued' || latest.status === 'running') return t('list.training');
                        if (latest.status === 'succeeded') {
                          const best = bestName(latest.best_model_id, latest.best_model_name);
                          const value =
                            latest.primary_metric && latest.primary_metric_value != null
                              ? ` ${metricName(latest.primary_metric)} ${formatDecimal(latest.primary_metric_value, 2)}`
                              : '';
                          return `${t('list.lastRun', { count })}${best ? ` · ${best}` : ''}${value}`;
                        }
                        return t('list.lastFailed');
                      })()}
                    </p>
                  </div>
                </Link>
                <div className="flex shrink-0 items-center gap-1">
                  <span className="pill-accent mr-2 text-[10px] uppercase tracking-wide">
                    {t('list.version', { version: spec.version })}
                  </span>
                  <span className="mr-2 hidden text-xs tabular-nums text-ink-500 dark:text-ink-400 sm:inline">
                    {formatDate(spec.created_at, 'date')}
                  </span>
                  <Button
                    variant="ghost"
                    icon={Copy}
                    aria-label={t('list.duplicateAria', { name: spec.name })}
                    title={t('management.duplicateSubmit')}
                    onClick={() => setDuplicating(spec)}
                  />
                  <Button
                    variant="ghost"
                    icon={LayoutTemplate}
                    aria-label={t('list.saveTemplateAria', { name: spec.name })}
                    title={t('management.saveTemplateTitle')}
                    onClick={() => setTemplating(spec)}
                  />
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    aria-label={t('list.deleteAria', { name: spec.name })}
                    title={t('actions.delete', { ns: 'common' })}
                    onClick={() => setDeleting(spec)}
                  />
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {specs.data && (
        <Pagination
          page={clampPage(listPage, specs.data.length)}
          total={specs.data.length}
          onPage={setListPage}
        />
      )}

      <TemplatesGallery
        wsId={wsId}
        projectId={projectId}
        onCreated={(id) => {
          qc.invalidateQueries({ queryKey: ['pipeline-specs', projectId] });
          nav(`/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${id}`);
        }}
      />
      <DuplicateDialog
        spec={duplicating}
        wsId={wsId}
        projectId={projectId}
        onClose={() => setDuplicating(null)}
      />
      <SaveTemplateDialog spec={templating} wsId={wsId} onClose={() => setTemplating(null)} />
      <DeleteDialog spec={deleting} projectId={projectId} onClose={() => setDeleting(null)} />

      <CreatePipelineDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        wsId={wsId}
        projectId={projectId}
        onCreated={(specId) => {
          qc.invalidateQueries({ queryKey: ['pipeline-specs', projectId] });
          nav(`/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${specId}?step=columns&welcome=new`);
        }}
      />
    </div>
  );
}

// ─── Create dialog ────────────────────────────────────────────────

function CreatePipelineDialog({
  open,
  onClose,
  wsId,
  projectId,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  wsId: string;
  projectId: string;
  onCreated: (specId: string) => void;
}) {
  const { t } = useTranslation('studio');
  const [name, setName] = useState('');
  const [task, setTask] = useState<TaskType>('classification');
  const [dataSourceId, setDataSourceId] = useState('');
  const [target, setTarget] = useState('');
  const [addDataOpen, setAddDataOpen] = useState(false);
  const [featuresOpen, setFeaturesOpen] = useState(false);
  // Steps, models and audit id of an applied copilot proposal; cleared when the
  // task or the data change, since they were proposed for those.
  const [applied, setApplied] = useState<AppliedProposal | null>(null);

  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: open && !!wsId,
  });
  const csvs = (dataSources.data ?? []).filter((d) => d.kind === 'csv_upload');

  const taskCfg = TASK_OPTIONS.find((o) => o.value === task) ?? TASK_OPTIONS[0];

  const profile = useQuery({
    queryKey: ['data-sources', dataSourceId, 'profile-for-create'],
    queryFn: () => dataSourcesApi.profile(dataSourceId, 1),
    enabled: open && !!dataSourceId && taskCfg.needsTarget,
  });

  const create = useMutation({
    mutationFn: async () => {
      // Ensure a Dataset snapshot exists — PipelineSpec.dataset_id is a FK
      // to `datasets`, not `data_sources`. The API resolves it back to this
      // DataSource on every read, so nothing needs remembering client-side.
      let datasets = await datasetsApi.list(dataSourceId);
      if (datasets.length === 0) {
        await datasetsApi.refresh(dataSourceId);
        datasets = await datasetsApi.list(dataSourceId);
      }
      const dataset = datasets[datasets.length - 1];
      if (!dataset) throw new Error(t('management.snapshotError'));

      return pipelineSpecsApi.create(projectId, {
        name: name.trim(),
        task,
        target_column: taskCfg.needsTarget ? target.trim() || null : null,
        dataset_id: dataset.id,
        steps: applied?.steps ?? [],
        model_selection: applied?.modelSelection ?? { mode: 'single' },
      });
    },
    onSuccess: (spec) => {
      if (applied?.consultationId) void copilotApi.decide(applied.consultationId, 'accepted').catch(() => undefined);
      setApplied(null);
      setName('');
      setDataSourceId('');
      setTarget('');
      onCreated(spec.id);
    },
  });

  // A reopened dialog starts clean: no error left over from the last attempt.
  const resetCreate = create.reset;
  useEffect(() => {
    if (open) resetCreate();
  }, [open, resetCreate]);

  // Why the button is off, written next to it instead of leaving it greyed out silently.
  const missing = !name.trim()
    ? 'list.needName'
    : !dataSourceId
      ? 'list.needDataSource'
      : taskCfg.needsTarget && !target.trim()
        ? 'list.needTarget'
        : null;

  const canSubmit =
    name.trim().length > 0 &&
    dataSourceId !== '' &&
    (!taskCfg.needsTarget || target.trim().length > 0) &&
    !create.isPending;

  return (
    <>
    <Dialog
      open={open}
      onClose={onClose}
      title={t('list.newPipeline')}
      description={t('list.createBody')}
      footer={
        <div className="flex items-center justify-end gap-2 w-full">
          <Button onClick={onClose} data-dialog-close>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button variant="primary" disabled={!canSubmit} onClick={() => create.mutate()}>
            {create.isPending ? t('management.creating') : t('management.createPipeline')}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <div>
          <label className="field" htmlFor="pipeline-name">
            {t('fields.name', { ns: 'common' })}
          </label>
          <input
            id="pipeline-name"
            className="input"
            value={name}
            maxLength={PIPELINE_NAME_MAX}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('list.namePlaceholder')}
          />
        </div>

        <div>
          <WithHelp id="studio.pipelineData">
            <label className="field" htmlFor="pipeline-dataset">
              {t('management.datasetLabel')}
            </label>
          </WithHelp>
          {csvs.length === 0 ? (
            <p className="text-xs text-ink-500 dark:text-ink-400">
              {t('list.noCsvSources')}{' '}
              <button
                type="button"
                className="font-medium text-accent-600 hover:underline dark:text-accent-400"
                onClick={() => setAddDataOpen(true)}
              >
                {t('list.uploadCsv')}
              </button>
            </p>
          ) : (
            <Select
              id="pipeline-dataset"
              value={dataSourceId}
              onChange={(v) => {
                setDataSourceId(v);
                setApplied(null);
              }}
              options={[
                { value: '', label: t('list.pickDataSource') },
                ...csvs.map((d) => ({ value: d.id, label: d.name })),
              ]}
            />
          )}
          <button
            type="button"
            className="mt-1.5 text-xs font-medium text-accent-600 hover:underline dark:text-accent-400"
            onClick={() => setFeaturesOpen(true)}
          >
            {t('list.fromFeatureStore')}
          </button>
        </div>

        <CopilotBox
          wsId={wsId}
          dataSourceId={dataSourceId}
          onDiscard={() => setApplied(null)}
          onApply={(p) => {
            setApplied(p);
            setTask(p.task);
            setTarget(p.target);
            if (!name.trim() && p.name) setName(p.name.slice(0, PIPELINE_NAME_MAX));
          }}
        />

        <div>
          <WithHelp id="studio.task">
            <label className="field" htmlFor="pipeline-task">
              {t('list.taskLabel')}
            </label>
          </WithHelp>
          <Select
            id="pipeline-task"
            value={task}
            onChange={(v) => {
              setTask(v as TaskType);
              setTarget('');
              setApplied(null);
            }}
            options={TASK_OPTIONS.map((o) => ({ value: o.value, label: t(o.label) }))}
          />
        </div>

        {taskCfg.needsTarget && dataSourceId && (
          <div>
            <WithHelp id="terms.target">
              <label className="field" htmlFor="pipeline-target">
                {t('management.targetLabel')}
              </label>
            </WithHelp>
            {profile.data?.columns && profile.data.columns.length > 0 ? (
              <Select
                id="pipeline-target"
                value={target}
                onChange={setTarget}
                options={[
                  { value: '', label: t('list.pickColumn') },
                  ...profile.data.columns.map((c) => ({ value: c.name, label: c.name })),
                ]}
              />
            ) : (
              <input
                id="pipeline-target"
                className="input"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                placeholder={t('management.targetPlaceholder')}
              />
            )}
            {task === 'time_series' && (
              <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">
                {t('list.timeSeriesTargetHint')}
              </p>
            )}
          </div>
        )}

        {missing && !create.error && (
          <p className="text-xs text-ink-500 dark:text-ink-400" data-testid="create-missing">
            {t(missing)}
          </p>
        )}
        {create.error && (
          <p className="error" role="alert">
            {errorMessage(create.error)}
          </p>
        )}
      </div>
    </Dialog>
    <AddDataDialog
      workspaceId={wsId}
      open={addDataOpen}
      initialTab="samples"
      onClose={() => setAddDataOpen(false)}
      onAdded={(_name, created) => {
        if (!created) return;
        setDataSourceId(created.id);
        const suggestion = created as Partial<GalleryCreated>;
        if (suggestion.suggested_task) {
          setTask(suggestion.suggested_task);
          setTarget(suggestion.suggested_target ?? '');
        }
      }}
    />
    <TrainingSetDialog
      open={featuresOpen}
      onClose={() => setFeaturesOpen(false)}
      wsId={wsId}
      projectId={projectId}
      onBuilt={(set) => {
        setFeaturesOpen(false);
        if (set.data_source_id) {
          setDataSourceId(set.data_source_id);
          setApplied(null);
        }
      }}
    />
    </>
  );
}
