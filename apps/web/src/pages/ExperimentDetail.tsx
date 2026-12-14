/**
 * /workspaces/:wsId/projects/:projectId/experiments/:experimentId
 *
 * Header (primary "New run" for editors, "Delete experiment" in the overflow
 * for project managers), then tabs: runs table, setup params, comments. The
 * "New run" dialog holds the plan, the model picker (plan=create) and the
 * data-source picker.
 *
 * Data-source defaulting (the user-facing fix):
 *   1. If the experiment has previous runs, use whatever the most recent
 *      one ran against (CSV upload or sklearn sample).
 *   2. Otherwise, default to the first CSV in this workspace.
 *   3. Sklearn samples only show in the dropdown when no CSVs are
 *      registered (so a one-click demo still works), or as fallback when
 *      a previous run used one.
 */

import { RunBreadthOptions, type BreadthChoice } from '@/components/RunBreadthOptions';
import { WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Plus, Trash2 } from 'lucide-react';
import { Trans, useTranslation } from 'react-i18next';
import {
  dataSourcesApi,
  describeApi,
  experimentsApi,
  runsApi,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { displayExperimentName } from '@/nav/routes';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { CommentsPanel } from '@/components/CommentsPanel';
import type { Run, RunCreate, RunPlan, RunStatus, TaskType } from '@/api/types';
import { EMPTY_VALUE, formatDateTime, formatDuration } from '@/i18n/format';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { Tabs } from '@/components/ui/Tabs';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { planLimitFromError } from '@/api/planLimit';

const STATUS_KEY = {
  queued: 'experimentDetail.status.queued',
  running: 'experimentDetail.status.running',
  succeeded: 'experimentDetail.status.succeeded',
  failed: 'experimentDetail.status.failed',
  cancelled: 'experimentDetail.status.cancelled',
} as const satisfies Record<RunStatus, string>;

const TASK_KEY = {
  classification: 'experimentDetail.task.classification',
  regression: 'experimentDetail.task.regression',
  clustering: 'experimentDetail.task.clustering',
  anomaly: 'experimentDetail.task.anomaly',
  time_series: 'experimentDetail.task.time_series',
} as const satisfies Record<TaskType, string>;

const PLAN_KEY = {
  compare: 'experimentDetail.newRun.planShort.compare',
  create: 'experimentDetail.newRun.planShort.create',
  search: 'experimentDetail.newRun.planShort.search',
  setup: 'experimentDetail.newRun.planShort.setup',
} as const satisfies Record<RunPlan, string>;

const STATUS_PILL: Record<string, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
  cancelled: 'pill-warn',
};

/** Sklearn sample datasets — surfaced only when no CSVs are registered. */
const SKLEARN_SAMPLES = [
  { value: 'sklearn:iris', name: 'iris', task: 'classification' },
  { value: 'sklearn:wine', name: 'wine', task: 'classification' },
  { value: 'sklearn:breast_cancer', name: 'breast_cancer', task: 'classification' },
  { value: 'sklearn:diabetes', name: 'diabetes', task: 'regression' },
] as const satisfies readonly { value: string; name: string; task: TaskType }[];

/** Pick a sensible default source for the next run from prior runs + CSVs. */
function pickDefaultSource(
  runs: Run[] | undefined,
  csvs: { id: string; name: string }[],
): string {
  if (runs && runs.length > 0) {
    // Prefer the most recent run's data source if it's still around.
    for (const r of runs) {
      const snap = (r.snapshot ?? {}) as {
        data_source_id?: string;
        sklearn_dataset?: string;
      };
      if (snap.data_source_id && csvs.find((d) => d.id === snap.data_source_id)) {
        return snap.data_source_id;
      }
      if (snap.sklearn_dataset) {
        return `sklearn:${snap.sklearn_dataset}`;
      }
    }
  }
  if (csvs.length > 0) return csvs[0].id;
  return SKLEARN_SAMPLES[0].value;
}

export function ExperimentDetail() {
  const {
    wsId = '',
    projectId = '',
    experimentId = '',
  } = useParams<{ wsId: string; projectId: string; experimentId: string }>();
  const qc = useQueryClient();
  const nav = useNavigate();
  const { t } = useTranslation('experiments');
  const [runDialogOpen, setRunDialogOpen] = useState(false);
  const [expTab, setExpTab] = useState<'runs' | 'setup' | 'comments'>('runs');
  const [runsPageRaw, setRunsPage] = useState(0);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [typedName, setTypedName] = useState('');
  const { canEdit, canManage } = useProjectAccess(projectId);

  const experiment = useQuery({
    queryKey: ['experiments', projectId, experimentId],
    queryFn: () => experimentsApi.get(projectId, experimentId),
    enabled: !!projectId && !!experimentId,
  });

  const runs = useQuery({
    queryKey: ['runs', 'for-experiment', experimentId],
    queryFn: () => runsApi.listForExperiment(experimentId),
    enabled: !!experimentId,
    refetchInterval: (q) => {
      const data = q.state.data;
      if (!data) return false;
      const pending = data.some(
        (r) => r.status === 'queued' || r.status === 'running',
      );
      return pending ? 2000 : false;
    },
  });

  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });

  const models = useQuery({
    queryKey: ['describe', 'models', experiment.data?.task],
    queryFn: () => describeApi.models(experiment.data!.task),
    enabled: !!experiment.data?.task,
    staleTime: 10 * 60 * 1000,
  });

  // ────────── new-run form state
  const [plan, setPlan] = useState<RunPlan>('compare');
  const [breadth, setBreadth] = useState<BreadthChoice>({ planParams: {}, computeAgentId: null, blocked: false });
  const [modelId, setModelId] = useState('');
  const [source, setSource] = useState<string>('');

  const csvs = useMemo(
    () => (dataSources.data ?? []).filter((d) => d.kind === 'csv_upload'),
    [dataSources.data],
  );

  // Plan "create" needs a model: start from the first one the engine can run
  // here instead of a hard-coded id the task may not offer.
  useEffect(() => {
    if (modelId || !models.data) return;
    const first = models.data.find((m) => m.is_available);
    if (first) setModelId(first.id);
  }, [modelId, models.data]);

  // Resolve sensible default source whenever data lands.
  useEffect(() => {
    if (source) return; // user already chose
    if (dataSources.isLoading || runs.isLoading) return;
    setSource(
      pickDefaultSource(
        runs.data,
        csvs.map((d) => ({ id: d.id, name: d.name })),
      ),
    );
  }, [source, dataSources.isLoading, runs.isLoading, runs.data, csvs]);

  // The dropdown lists CSV uploads first. Sklearn samples appear only when
  // there are zero CSVs (true demo case) OR when a prior run used one (so
  // the user can re-pick the same demo source they ran before).
  const sourceOptions = useMemo(() => {
    const csvOpts = csvs.map((d) => ({
      value: d.id,
      label: `${d.name}`,
      kind: 'csv' as const,
    }));
    const usedSklearn = new Set<string>();
    for (const r of runs.data ?? []) {
      const v = (r.snapshot as { sklearn_dataset?: string } | null)
        ?.sklearn_dataset;
      if (v) usedSklearn.add(v);
    }
    const showSklearn = csvOpts.length === 0 || usedSklearn.size > 0;
    const sklearnOpts = showSklearn
      ? SKLEARN_SAMPLES.map((s) => ({
          value: s.value,
          label: t('experimentDetail.newRun.sampleOption', {
            name: s.name,
            task: t(TASK_KEY[s.task]),
          }),
          kind: 'sklearn' as const,
        }))
      : [];
    return { csvOpts, sklearnOpts };
  }, [csvs, runs.data, t]);

  // Map data_source_id → friendly name for the runs table.
  const sourceLabelMap = useMemo(() => {
    const m: Record<string, string> = {};
    for (const d of csvs) m[d.id] = d.name;
    return m;
  }, [csvs]);

  const submitRun = useMutation({
    mutationFn: () => {
      const body: RunCreate = {
        plan,
        model_id: plan === 'create' ? modelId : null,
      };
      if (source.startsWith('sklearn:')) {
        body.sklearn_dataset = source.slice('sklearn:'.length);
      } else {
        body.data_source_id = source;
      }
      if (plan === 'compare' || plan === 'search') {
        if (Object.keys(breadth.planParams).length) body.plan_params = { ...breadth.planParams };
        if (breadth.computeAgentId) body.compute_agent_id = breadth.computeAgentId;
      }
      if (plan === 'search') {
        body.plan_params = {
          ...(body.plan_params ?? {}),
          variants: [
            {},
            { normalize: true },
            { normalize: true, transformation: true },
          ],
        };
      }
      return runsApi.submit(experimentId, body);
    },
    onSuccess: (run) => {
      qc.invalidateQueries({
        queryKey: ['runs', 'for-experiment', experimentId],
      });
      setRunDialogOpen(false);
      nav(`/runs/${run.id}`);
    },
  });

  const runsPage = clampPage(runsPageRaw, runs.data?.length ?? 0);
  const setupEntries = Object.entries(experiment.data?.setup_params ?? {});
  const noCsvs = !dataSources.isLoading && csvs.length === 0;
  // Training only reads CSV uploads (runs/dispatch.py); say so when others exist.
  const hiddenSources = (dataSources.data?.length ?? 0) - csvs.length;
  const experimentName = experiment.data ? displayExperimentName(experiment.data.name) : '';

  const remove = useMutation({
    mutationFn: () => experimentsApi.remove(projectId, experimentId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['experiments', projectId] });
      qc.removeQueries({ queryKey: ['experiments', projectId, experimentId] });
      setDeleteOpen(false);
      nav(`/workspaces/${wsId}/projects/${projectId}`, { replace: true });
    },
  });
  const closeDelete = () => {
    if (remove.isPending) return;
    setDeleteOpen(false);
    setTypedName('');
    remove.reset();
  };
  const newRun =
    canEdit && experiment.data
      ? { label: t('experimentDetail.newRun.title'), icon: Plus, onClick: () => setRunDialogOpen(true) }
      : undefined;

  return (
    <div className="space-y-8">
      {/* ─── Header ──────────────────────────────────────────── */}
      <PageHeader
        title={experiment.data ? experimentName : t('states.loading', { ns: 'common' })}
        primary={newRun}
        overflow={
          canManage && experiment.data
            ? [
                {
                  label: t('experimentDetail.delete.action'),
                  icon: Trash2,
                  destructive: true,
                  onSelect: () => setDeleteOpen(true),
                },
              ]
            : []
        }
        meta={
          experiment.data ? (
            <>
              <span className="pill-neutral">
                {experiment.data.task in TASK_KEY
                  ? t(TASK_KEY[experiment.data.task])
                  : experiment.data.task}
              </span>
              {experiment.data.target && (
                <span className="ml-2">
                  <Trans
                    t={t}
                    i18nKey="experimentDetail.target"
                    values={{ target: experiment.data.target }}
                    components={{
                      col: <span className="font-mono text-ink-700 dark:text-ink-300" />,
                    }}
                  />
                </span>
              )}
            </>
          ) : undefined
        }
      />

      {experiment.isError && (
        <div role="alert" className="card flex flex-wrap items-center justify-between gap-3 text-sm text-danger-600 dark:text-danger-400">
          <span>{errorMessage(experiment.error)}</span>
          <Button onClick={() => void experiment.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
        </div>
      )}

      {/* ─── Main ────────────────────────────────────────────── */}
      <Tabs
        tabs={[
          { value: 'runs', label: t('experimentDetail.tabs.runs'), badge: runs.data?.length ?? '' },
          { value: 'setup', label: t('experimentDetail.tabs.setup'), badge: setupEntries.length },
          { value: 'comments', label: t('experimentDetail.tabs.comments') },
        ]}
        value={expTab}
        onChange={setExpTab}
        aria-label={t('experimentDetail.tabsAria')}
      >
        {expTab === 'runs' ? (
        <section>
          <h2 className="sr-only">{t('experimentDetail.tabs.runs')}</h2>

          {runs.isLoading && (
            <div className="card text-sm text-ink-500 dark:text-ink-400">{t('states.loading', { ns: 'common' })}</div>
          )}
          {runs.error && (
            <div role="alert" className="card flex flex-wrap items-center justify-between gap-3 text-sm text-danger-600 dark:text-danger-400">
              <span>{errorMessage(runs.error)}</span>
              <Button onClick={() => void runs.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
            </div>
          )}

          {runs.data && runs.data.length === 0 && (
            <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-10 text-center">
              <h3 className="text-base font-semibold text-ink-900 dark:text-ink-50">
                {t('experimentDetail.runsEmptyTitle')}
              </h3>
              <p className="mt-1.5 text-sm text-ink-500 dark:text-ink-400">
                {t('experimentDetail.runsEmptyBody')}
              </p>
            </div>
          )}

            {runs.data && runs.data.length > 0 && (
              <div className="card overflow-hidden p-0 mb-3">
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900">
                      <tr>
                        <th className="px-4 py-2 text-left font-medium"><WithHelp id="runs.trialStatus">{t('fields.status', { ns: 'common' })}</WithHelp></th>
                        <th className="px-4 py-2 text-left font-medium"><WithHelp id="analysis.expPlan">{t('experimentDetail.columns.plan')}</WithHelp></th>
                        <th className="px-4 py-2 text-left font-medium"><WithHelp id="data.dataSource">{t('experimentDetail.columns.dataset')}</WithHelp></th>
                        <th className="px-4 py-2 text-right font-medium">{t('experimentDetail.columns.duration')}</th>
                        <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {paginate(runs.data, runsPage).map((r) => {
                        const snapshot = (r.snapshot ?? {}) as {
                          plan?: string;
                          sklearn_dataset?: string;
                          data_source_id?: string;
                        };
                        const planText = snapshot.plan
                          ? snapshot.plan in PLAN_KEY
                            ? t(PLAN_KEY[snapshot.plan as RunPlan])
                            : snapshot.plan
                          : EMPTY_VALUE;
                        const dsText = snapshot.sklearn_dataset
                          ? snapshot.sklearn_dataset
                          : snapshot.data_source_id
                            ? sourceLabelMap[snapshot.data_source_id] ??
                              `${snapshot.data_source_id.slice(0, 8)}…`
                            : EMPTY_VALUE;
                        return (
                          <tr
                            key={r.id}
                            className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                          >
                            <td className="px-4 py-2">
                              <Link to={`/runs/${r.id}`}>
                                <span
                                  className={`${STATUS_PILL[r.status] ?? 'pill-neutral'} capitalize`}
                                >
                                  {r.status in STATUS_KEY ? t(STATUS_KEY[r.status]) : r.status}
                                </span>
                              </Link>
                            </td>
                            <td className="px-4 py-2">
                              <span className="pill-neutral">{planText}</span>
                            </td>
                            <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                              {dsText}
                            </td>
                            <td className="px-4 py-2 text-right tabular-nums text-ink-700 dark:text-ink-300">
                              {r.duration_ms ? formatDuration(r.duration_ms) : EMPTY_VALUE}
                            </td>
                            <td className="px-4 py-2 text-xs text-ink-500 dark:text-ink-400 whitespace-nowrap">
                              {formatDateTime(r.created_at)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          {runs.data && (
            <Pagination page={runsPage} total={runs.data.length} onPage={setRunsPage} />
          )}
        </section>
        ) : expTab === 'comments' ? (
          <CommentsPanel target="experiment" targetId={experimentId} projectId={projectId} />
        ) : (
        <section>
          <h2 className="sr-only">{t('experimentDetail.tabs.setup')}</h2>
          {setupEntries.length === 0 ? (
            <p className="text-sm text-ink-500 dark:text-ink-400">
              {t('experimentDetail.setupEmpty')}
            </p>
          ) : (
            <dl data-i18n-ignore className="card grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2">
              {setupEntries.map(([k, v]) => (
                <div
                  key={k}
                  className="flex items-baseline justify-between gap-3 text-sm"
                >
                  <dt className="text-ink-500 dark:text-ink-400 font-mono text-xs">{k}</dt>
                  <dd className="text-ink-900 dark:text-ink-50 font-mono text-xs truncate">
                    {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </section>
        )}
      </Tabs>


      {/* ─── New-run dialog (opens from header CTA) ──────────── */}
      <Dialog
        open={runDialogOpen}
        onClose={() => !submitRun.isPending && setRunDialogOpen(false)}
        title={t('experimentDetail.newRun.title')}
        description={t('experimentDetail.newRun.description', { name: displayExperimentName(experiment.data?.name ?? '') })}
        size="md"
      >
        <div className="space-y-4">
          <div>
            <HelpLabel htmlFor="plan" help="analysis.expPlan">
              {t('experimentDetail.newRun.planLabel')}
            </HelpLabel>
            <select
              id="plan"
              className="input"
              value={plan}
              onChange={(e) => setPlan(e.target.value as RunPlan)}
            >
              <option value="compare">{t('experimentDetail.newRun.plans.compare')}</option>
              <option value="create">{t('experimentDetail.newRun.plans.create')}</option>
              <option value="search">{t('experimentDetail.newRun.plans.search')}</option>
              <option value="setup">{t('experimentDetail.newRun.plans.setup')}</option>
            </select>
          </div>

          {plan === 'create' && (
            <div>
              <HelpLabel htmlFor="model" help="analysis.expModel">
                {t('experimentDetail.newRun.modelLabel')}
              </HelpLabel>
              <select
                id="model"
                className="input"
                value={modelId}
                onChange={(e) => setModelId(e.target.value)}
                disabled={models.isLoading || !models.data}
              >
                {(models.data ?? []).map((m) => (
                  <option
                    key={m.id}
                    value={m.id}
                    disabled={!m.is_available}
                  >
                    {t(
                      m.is_available
                        ? 'experimentDetail.newRun.modelOption'
                        : 'experimentDetail.newRun.modelOptionUnavailable',
                      { id: m.id, name: m.name },
                    )}
                  </option>
                ))}
              </select>
              {models.error && (
                <p className="text-sm text-danger-600 mt-1">
                  {errorMessage(models.error)}
                </p>
              )}
            </div>
          )}

          <div>
            <HelpLabel htmlFor="source" help="data.dataSource">
              {t('experimentDetail.newRun.sourceLabel')}
            </HelpLabel>
            <select
              id="source"
              className="input"
              value={source}
              onChange={(e) => setSource(e.target.value)}
              disabled={dataSources.isLoading}
            >
              {sourceOptions.csvOpts.length > 0 && (
                <optgroup label={t('experimentDetail.newRun.csvGroup')}>
                  {sourceOptions.csvOpts.map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label}
                    </option>
                  ))}
                </optgroup>
              )}
              {sourceOptions.sklearnOpts.length > 0 && (
                <optgroup label={t('experimentDetail.newRun.samplesGroup')}>
                  {sourceOptions.sklearnOpts.map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
            {noCsvs ? (
              <p className="text-xs text-ink-500 dark:text-ink-400 mt-1.5">
                {t('experimentDetail.newRun.noCsvs')}{' '}
                <Link
                  to={`/workspaces/${wsId}/projects/${projectId}`}
                  className="text-accent-600 hover:underline"
                  onClick={() => setRunDialogOpen(false)}
                >
                  {t('experimentDetail.newRun.uploadOne')}
                </Link>
              </p>
            ) : (
              <p className="text-xs text-ink-500 dark:text-ink-400 mt-1.5">
                {t('experimentDetail.newRun.defaultsHint')}
              </p>
            )}
            {hiddenSources > 0 && (
              <p className="text-xs text-ink-500 dark:text-ink-400 mt-1.5">
                {t('experimentDetail.newRun.hiddenSources', { count: hiddenSources })}
              </p>
            )}
          </div>

          {(plan === 'compare' || plan === 'search') && wsId ? (
            <RunBreadthOptions wsId={wsId} onChange={setBreadth} />
          ) : null}

          {submitRun.error &&
            (planLimitFromError(submitRun.error) ? (
              <PlanLimitNotice error={submitRun.error} workspaceId={wsId} />
            ) : (
              <p className="text-sm text-danger-600">
                {errorMessage(submitRun.error)}
              </p>
            ))}

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              className="btn-secondary"
              onClick={() => setRunDialogOpen(false)}
              disabled={submitRun.isPending}
            >
              {t('actions.cancel', { ns: 'common' })}
            </button>
            <button
              className="btn-primary"
              disabled={submitRun.isPending || !source || (plan === 'create' && !modelId) || breadth.blocked}
              onClick={() => submitRun.mutate()}
            >
              {submitRun.isPending
                ? t('experimentDetail.newRun.submitting')
                : t('experimentDetail.newRun.submit')}
            </button>
          </div>
        </div>
      </Dialog>

      {/* ─── Delete experiment (type its name to confirm) ───── */}
      <Dialog
        open={deleteOpen}
        onClose={closeDelete}
        title={t('experimentDetail.delete.title')}
        description={t('experimentDetail.delete.body', { name: experimentName })}
        size="sm"
        footer={
          <>
            <Button onClick={closeDelete} disabled={remove.isPending}>
              {t('actions.cancel', { ns: 'common' })}
            </Button>
            <Button
              variant="primary"
              icon={Trash2}
              disabled={typedName.trim() !== experimentName || remove.isPending}
              onClick={() => remove.mutate()}
              className="!border-red-600 !bg-red-600 hover:!bg-red-700"
            >
              {remove.isPending ? t('experimentDetail.delete.deleting') : t('experimentDetail.delete.confirm')}
            </Button>
          </>
        }
      >
        <HelpLabel htmlFor="delete-experiment-name" help="analysis.expDeleteConfirm">
          {t('experimentDetail.delete.typeToConfirm', { name: experimentName })}
        </HelpLabel>
        <input
          id="delete-experiment-name"
          className="input"
          value={typedName}
          autoComplete="off"
          onChange={(e) => setTypedName(e.target.value)}
        />
        {remove.error && (
          <p role="alert" className="mt-3 text-sm text-danger-600 dark:text-danger-400">
            {errorMessage(remove.error)}
          </p>
        )}
      </Dialog>
    </div>
  );
}
