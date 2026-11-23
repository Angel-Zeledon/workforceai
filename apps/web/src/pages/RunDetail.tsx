/**
 * /runs/:runId — the run page (spec 2.2 / 2.4): one header and URL tabs
 *
 *   Leaderboard  best model, ranked trials, Blend / Stack / Compare picks
 *   Compare      two trials side by side (`&a=<trial>&b=<trial>`)
 *   Training     (`?tab=log`) how it was trained, live progress, worker load,
 *                event log, failure diagnosis and the frozen request snapshot
 *   Comments     discussion thread
 *   Forecast     forecast workbench (time-series runs only)
 *
 * Without `?tab=` the tab follows the run's state: Log while it is queued,
 * running or failed, Leaderboard once it is done. The run row polls every 2s
 * while pending, so the header and tabs stay fresh even if the WebSocket
 * drops; polling stops once the run is terminal.
 */

import { useEffect, useId, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { BookMarked, Download, FileArchive, FileText, ListTree, Rocket, RotateCcw } from 'lucide-react';
import { modelsZipFilename, modelsZipPath } from '@/api/downloads';
import { pipelinesApi, runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { Pipeline } from '@/api/types';
import { CommentsPanel } from '@/components/CommentsPanel';
import { DeployFromPipelineDialog } from '@/components/DeployFromPipelineDialog';
import { Dialog } from '@/components/Dialog';
import { EventLogDrawer } from '@/components/EventLogDrawer';
import { FailureDebuggerCard } from '@/components/FailureDebuggerCard';
import { useModelFormats } from '@/components/ModelDownload';
import { RunExplainerCard } from '@/components/RunExplainerCard';
import { RunRunningCard } from '@/components/RunRunningCard';
import { TrainingChart } from '@/components/TrainingChart';
import { TrainingSetupCard } from '@/components/TrainingSetupCard';
import { WorkerLoadCard } from '@/components/WorkerLoadCard';
import { DeployExportPanel } from '@/components/deploy/DeployExportPanel';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import type { MenuEntry } from '@/components/ui/OverflowMenu';
import { PageHeader, type HeaderAction } from '@/components/ui/PageHeader';
import { Tabs, type TabItem } from '@/components/ui/Tabs';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, formatDuration, formatInteger } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { useUrlTab } from '@/nav/useUrlTab';
import { useDownloads } from '@/state/downloads';
import { ForecastPanel } from './ForecastWorkbench';
import { RunLeaderboard } from './RunResults';
import { TrialComparePanel } from './TrialCompare';
import {
  defaultRunTab,
  forecastSummary,
  isRunPending,
  useRunResults,
  type RunResultsData,
  type RunTabId,
} from './useRunResults';

const STATUS_PILL: Record<string, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
  cancelled: 'pill-warn',
};

const RUN_STATUS = {
  queued: 'runStatus.queued',
  running: 'runStatus.running',
  succeeded: 'runStatus.succeeded',
  failed: 'runStatus.failed',
  cancelled: 'runStatus.cancelled',
} as const;
type RunStatusKey = (typeof RUN_STATUS)[keyof typeof RUN_STATUS];

export function RunDetail() {
  const { t } = useTranslation('runs');
  const { runId = '' } = useParams<{ runId: string }>();
  const qc = useQueryClient();
  const data = useRunResults(runId);
  const { run, experiment, spec, snap, task, items, best, trainAgainPath } = data;
  const r = run.data;
  const pending = isRunPending(r?.status);
  const succeeded = r?.status === 'succeeded';
  // Viewers of the project see the run but not the actions that change it.
  const { canEdit } = useProjectAccess(r?.project_id);

  const cancel = useMutation({
    mutationFn: () => runsApi.cancel(runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs', runId] }),
  });

  const tabItems: TabItem<RunTabId>[] = [
    { value: 'leaderboard', label: t('runPage.tabs.leaderboard'), badge: items.length || undefined },
    { value: 'compare', label: t('runPage.tabs.compare') },
    { value: 'log', label: t('runPage.tabs.log') },
    { value: 'comments', label: t('runPage.tabs.comments') },
    ...(task === 'time_series'
      ? [{ value: 'forecast' as const, label: t('runPage.tabs.forecast') }]
      : []),
  ];
  const tab = useUrlTab<RunTabId>({
    tabs: tabItems,
    defaultValue: defaultRunTab(r?.status),
    'aria-label': t('runPage.tabsAria'),
  });

  // Event log drawer — auto-opens once when the run starts running so users
  // see live activity without having to discover the button. ``?log=1``
  // (TrialDetail after a tune / ensemble submit) opens it on first render.
  const [searchParams, setSearchParams] = useSearchParams();
  const [logOpen, setLogOpen] = useState(() => searchParams.get('log') === '1');
  const [autoOpened, setAutoOpened] = useState(false);
  useEffect(() => {
    if (r && !autoOpened && r.status === 'running') {
      setAutoOpened(true);
      setLogOpen(true);
    }
  }, [r, autoOpened]);
  // Strip the ``?log=1`` flag once consumed so later navigations don't reopen it.
  useEffect(() => {
    if (searchParams.get('log') === '1') {
      const next = new URLSearchParams(searchParams);
      next.delete('log');
      setSearchParams(next, { replace: true });
    }
    // run once on mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startDownload = useDownloads((s) => s.start);
  const modelFormats = useModelFormats();
  const [deployOpen, setDeployOpen] = useState(false);
  const [registerOpen, setRegisterOpen] = useState(false);

  const openCompare = (a: string, b: string) =>
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set('tab', 'compare');
        next.set('a', a);
        next.set('b', b);
        return next;
      },
      { replace: true },
    );

  if (run.isLoading) {
    return <p className="py-6 text-sm text-ink-500 dark:text-ink-400">{t('runPage.loading')}</p>;
  }
  if (run.isError || !r) {
    return (
      <div className="space-y-3 py-6">
        <p className="text-sm text-red-600 dark:text-red-400">
          {run.error ? errorMessage(run.error) : t('runResults.runError')}
        </p>
        <Button onClick={() => void run.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
      </div>
    );
  }

  const statusKey = (RUN_STATUS as Record<string, RunStatusKey | undefined>)[r.status];

  // ── Meta line: where the run came from, what it trained, when.
  const sourceHref = trainAgainPath;
  const source = spec.data ? (
    <Link to={sourceHref ?? '#'} className="text-accent-600 hover:underline dark:text-accent-400">
      {r.pipeline_spec_version != null
        ? t('runPage.pipelineVersion', { name: spec.data.name, version: r.pipeline_spec_version })
        : spec.data.name}
    </Link>
  ) : experiment.data && r.workspace_id && r.project_id ? (
    <Link
      to={`/workspaces/${r.workspace_id}/projects/${r.project_id}/experiments/${r.experiment_id}`}
      className="text-accent-600 hover:underline dark:text-accent-400"
    >
      {displayExperimentName(experiment.data.name)}
    </Link>
  ) : null;
  const target =
    snap.sklearn_dataset ??
    (experiment.data?.target ? t('runResults.target', { target: experiment.data.target }) : null);
  const metaParts: ReactNode[] = [
    source,
    task ? t(`taskType.${task}`, { defaultValue: task }) : null,
    target,
    task === 'time_series' ? forecastSummary(snap.setup_params, t) : null,
    items.length > 0 ? t('runPage.models', { count: items.length, n: formatInteger(items.length) }) : null,
    r.duration_ms != null ? (
      <Trans
        t={t}
        i18nKey="runDetail.ranFor"
        values={{ duration: formatDuration(r.duration_ms) }}
        components={{ d: <span className="font-mono text-ink-700 dark:text-ink-300" /> }}
      />
    ) : null,
    r.started_at ? t('runResults.started', { date: formatDateTime(r.started_at) }) : null,
  ].filter((p) => p !== null && p !== undefined && p !== '');
  const meta = metaParts.length ? (
    <>
      {metaParts.map((p, i) => (
        <span key={i} className="inline-flex items-center gap-x-2.5">
          {i > 0 && (
            <span aria-hidden className="hidden text-ink-300 sm:inline dark:text-ink-600">
              ·
            </span>
          )}
          <span>{p}</span>
        </span>
      ))}
    </>
  ) : undefined;

  // ── Actions (spec 2.4): one primary, at most two secondary, the rest in "...".
  const trainAgain: HeaderAction | null = trainAgainPath
    ? { label: t('runPage.trainAgain'), icon: RotateCcw, to: trainAgainPath }
    : null;
  const eventLog: HeaderAction = {
    label: t('runPage.eventLog'),
    icon: FileText,
    onClick: () => setLogOpen(true),
  };
  const primary: HeaderAction | undefined = succeeded
    ? { label: t('runPage.deployBest'), icon: Rocket, onClick: () => setDeployOpen(true) }
    : !pending && trainAgain
      ? trainAgain
      : undefined;
  const withFile = items.filter((x) => x.has_artifact);
  const downloadMenu: HeaderAction | null =
    withFile.length > 0
      ? {
          label: t('actions.download', { ns: 'common' }),
          icon: Download,
          menu: [
            {
              label: t('downloads.all', { n: withFile.length }),
              icon: FileArchive,
              onSelect: () =>
                void startDownload({
                  key: `${runId}:zip:all`,
                  label: t('downloads.allLabel', { count: withFile.length, n: withFile.length }),
                  path: modelsZipPath(runId),
                  filename: modelsZipFilename(
                    experiment.data ? displayExperimentName(experiment.data.name) : null,
                    runId,
                  ),
                  expectedBytes: withFile.reduce((sum, x) => sum + (x.size_bytes ?? 0), 0) || null,
                }),
            },
            ...(best
              ? [
                  { type: 'heading' as const, label: t('runPage.downloadBest') },
                  ...modelFormats({
                    runId,
                    trialId: best.id,
                    modelId: best.model_id,
                    name: data.nameOf(best),
                    isBaseline: best.is_baseline,
                    status: best.status,
                    hasArtifact: best.has_artifact,
                    sizeBytes: best.size_bytes,
                  }),
                ]
              : []),
          ],
        }
      : null;
  const secondary: HeaderAction[] = pending
    ? [eventLog]
    : [...(succeeded && trainAgain ? [trainAgain] : []), ...(downloadMenu ? [downloadMenu] : [])];
  const runName = spec.data?.name ?? (experiment.data ? displayExperimentName(experiment.data.name) : null);
  const title = runName
    ? t('runPage.titleNamed', { name: runName, date: formatDateTime(r.started_at ?? r.created_at) })
    : t('runPage.title', { id: runId.slice(0, 6) });
  const overflow: MenuEntry[] = [
    ...(!pending ? [{ label: t('runPage.eventLog'), icon: FileText, onSelect: () => setLogOpen(true) }] : []),
    ...(succeeded
      ? [{ label: t('runPage.modelCard'), icon: ListTree, to: `/runs/${runId}/model-card` }]
      : []),
    ...(succeeded && best && canEdit
      ? [{ label: t('runPage.registerBest'), icon: BookMarked, onSelect: () => setRegisterOpen(true) }]
      : []),
    ...(canEdit && pending
      ? [
          {
            label: cancel.isPending ? t('runDetail.cancelling') : t('runPage.cancelRun'),
            destructive: true,
            disabled: cancel.isPending,
            onSelect: () => cancel.mutate(),
            confirm: {
              title: t('runPage.cancelTitle'),
              body: t('runPage.cancelBody'),
              confirmLabel: t('runPage.cancelRun'),
            },
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title={title}
        status={
          <span className={`${STATUS_PILL[r.status] ?? 'pill-neutral'} capitalize`}>
            {statusKey ? t(statusKey) : r.status}
          </span>
        }
        meta={meta}
        primary={primary}
        secondary={secondary}
        overflow={overflow}
        tabs={<Tabs {...tab.tabsProps} />}
      />
      {best && (
        <RegisterBestDialog
          runId={runId}
          trialId={best.id}
          open={registerOpen}
          onClose={() => setRegisterOpen(false)}
        />
      )}
      {cancel.error && <p className="error">{errorMessage(cancel.error)}</p>}

      <div {...tab.panelProps} className="space-y-5">
        {tab.value === 'leaderboard' && (
          <>
            <RunLeaderboard data={data} onCompare={openCompare} />
            {succeeded && <RunExplainerCard runId={runId} />}
            {succeeded && r.workspace_id && (
              <PromotedPipelinesSection runId={runId} workspaceId={r.workspace_id} />
            )}
          </>
        )}
        {tab.value === 'compare' && <TrialComparePanel data={data} />}
        {tab.value === 'log' && (
          <RunLogPanel
            data={data}
            runId={runId}
            status={r.status}
            error={r.error}
            startedAt={r.started_at ?? r.created_at}
            snapshot={(r.snapshot ?? {}) as Record<string, unknown>}
            onOpenEvents={() => setLogOpen(true)}
          />
        )}
        {tab.value === 'comments' && (
          <CommentsPanel target="run" targetId={runId} projectId={r.project_id} />
        )}
        {tab.value === 'forecast' && <ForecastPanel runId={runId} succeeded={succeeded} />}
      </div>

      <Dialog
        open={deployOpen}
        onClose={() => setDeployOpen(false)}
        title={t('runPage.deployBest')}
        description={t('runPage.deployDescription')}
        size="lg"
      >
        <DeployExportPanel
          runId={runId}
          workspaceId={r.workspace_id}
          trials={items}
          defaultTrialId={best?.id}
        />
      </Dialog>

      {/* Event log drawer — slides in from the right. */}
      <EventLogDrawer runId={runId} open={logOpen} onClose={() => setLogOpen(false)} />
    </div>
  );
}

// ─── Log tab ─────────────────────────────────────────────────────

function RunLogPanel({
  data,
  runId,
  status,
  error,
  startedAt,
  snapshot,
  onOpenEvents,
}: {
  data: RunResultsData;
  runId: string;
  status: string;
  error: string | null;
  startedAt: string;
  snapshot: Record<string, unknown>;
  onOpenEvents: () => void;
}) {
  const { t } = useTranslation('runs');
  const pending = isRunPending(status);
  const entries = Object.entries(snapshot);
  return (
    <div className="space-y-5">
      {error && (
        <pre className="card text-xs whitespace-pre-wrap break-words text-danger-600 dark:text-danger-500">
          {error}
        </pre>
      )}
      {status === 'failed' && <FailureDebuggerCard runId={runId} />}

      {/* While pending: animated progress card. */}
      {pending && (
        <RunRunningCard runId={runId} status={status as 'queued' | 'running'} startedAt={startedAt} />
      )}

      <TrainingSetupCard data={data} />

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2 className="inline-flex items-center gap-2 text-sm font-semibold text-ink-900 dark:text-ink-50">
              {t('runPage.eventLog')}
              {pending && (
                <span className="inline-flex h-1.5 w-1.5 rounded-full bg-accent-500 animate-pulse motion-reduce:animate-none" />
              )}
            </h2>
            <p className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">{t('eventLog.subtitle')}</p>
          </div>
          <Button icon={FileText} onClick={onOpenEvents}>
            {t('runPage.openEventLog')}
          </Button>
        </div>
      </Card>

      {/* Live worker load — per-trial status grid + ETA, also a timing summary afterwards. */}
      <WorkerLoadCard runId={runId} runIsTerminal={!pending} />

      {/* Live training chart — per-trial primary metric as ``model.created`` events land. */}
      <TrainingChart runId={runId} />

      {/* Request snapshot — exactly what was submitted, for reproducibility. */}
      <section>
        <h2 className="h-section">{t('runDetail.tabs.request')}</h2>
        <p className="text-xs text-ink-500 dark:text-ink-400 mb-3">{t('runDetail.snapshotHint')}</p>
        {entries.length === 0 ? (
          <p className="text-sm text-ink-500 dark:text-ink-400">{t('runDetail.snapshotEmpty')}</p>
        ) : (
          <dl className="card divide-y divide-ink-100 dark:divide-ink-800 p-0">
            {entries.map(([k, v]) => (
              <div key={k} className="grid grid-cols-3 gap-4 px-4 py-2.5 text-sm">
                <dt className="text-ink-500 dark:text-ink-400 font-mono text-xs col-span-1 truncate">{k}</dt>
                <dd className="text-ink-900 dark:text-ink-50 font-mono text-xs col-span-2 break-all">
                  {v == null ? (
                    <span className="text-ink-500 dark:text-ink-400">—</span>
                  ) : typeof v === 'object' ? (
                    JSON.stringify(v)
                  ) : (
                    String(v)
                  )}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </section>
    </div>
  );
}

// ─── Register the best model (pipeline + model registry version) ──

function RegisterBestDialog({
  runId,
  trialId,
  open,
  onClose,
}: {
  runId: string;
  trialId: string;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const id = useId();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const register = useMutation({
    mutationFn: () =>
      runsApi.trialPromote(runId, trialId, {
        name: name.trim(),
        description: description.trim() || undefined,
      }),
    onSuccess: () => {
      setName('');
      setDescription('');
      onClose();
      void qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      void qc.invalidateQueries({ queryKey: ['pipelines'] });
    },
  });
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('runPage.registerTitle')}
      description={t('trialDetail.promoteDescription')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) register.mutate();
        }}
      >
        <div>
          <label htmlFor={`${id}-name`} className="field">
            {t('fields.name', { ns: 'common' })}
          </label>
          <input
            id={`${id}-name`}
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('trialDetail.promoteNamePlaceholder')}
            required
          />
        </div>
        <div>
          <label htmlFor={`${id}-desc`} className="field">
            {t('trialDetail.descriptionOptional')}
          </label>
          <textarea
            id={`${id}-desc`}
            className="input"
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        {register.error && <p className="error">{errorMessage(register.error)}</p>}
        <div className="flex items-center justify-end gap-2 pt-2">
          <Button onClick={onClose} data-dialog-close>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button type="submit" variant="primary" disabled={!name.trim() || register.isPending}>
            {register.isPending ? t('modelCard.promoting') : t('runPage.registerSubmit')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

// ─── Promoted pipelines for this run ─────────────────────────────

function PromotedPipelinesSection({ runId, workspaceId }: { runId: string; workspaceId: string }) {
  const { t } = useTranslation('runs');
  const list = useQuery({
    queryKey: ['pipelines', 'by-workspace', workspaceId],
    queryFn: () => pipelinesApi.list(workspaceId),
    enabled: !!workspaceId,
    staleTime: 30_000,
  });
  const fromThisRun = (list.data ?? []).filter((p) => p.origin_run_id === runId);

  const [deployTarget, setDeployTarget] = useState<Pipeline | null>(null);
  const { canWrite } = useWorkspaceAccess(workspaceId);

  if (list.isPending) return null;
  if (fromThisRun.length === 0) {
    return (
      <section>
        <h2 className="h-section mb-3">{t('runDetail.tabs.promoted')}</h2>
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 px-6 py-8 text-center">
          <p className="text-sm text-ink-500 dark:text-ink-400">
            <Trans t={t} i18nKey="runDetail.promotedEmpty" components={{ b: <span className="font-medium" /> }} />
          </p>
        </div>
      </section>
    );
  }

  // Each Pipeline (session-56+) carries the registered_model_id of its
  // matching RegisteredModel — link there directly. Pre-session-56 rows
  // (no registry mirror) fall back to the workspace registry list.
  const registryHref = (p: Pipeline) =>
    p.registered_model_id
      ? `/workspaces/${workspaceId}/models/${p.registered_model_id}`
      : `/workspaces/${workspaceId}/models`;

  return (
    <section>
      <div className="flex items-baseline justify-between mb-3 gap-2 flex-wrap">
        <h2 className="h-section">
          {t('runDetail.tabs.promoted')}{' '}
          <span className="text-ink-500 dark:text-ink-400 font-normal">({formatInteger(fromThisRun.length)})</span>
        </h2>
      </div>
      <ul className="rounded-xl bg-white dark:bg-ink-900 border border-ink-200 dark:border-ink-800 shadow-soft-1 divide-y divide-ink-100 dark:divide-ink-800">
        {fromThisRun.map((p) => (
          <li key={p.id} className="px-4 py-3 flex items-center justify-between gap-3 flex-wrap">
            <div className="min-w-0 flex items-center gap-3">
              <span className="pill-accent">{t('runDetail.version', { version: p.version })}</span>
              <div className="min-w-0">
                <Link
                  to={registryHref(p)}
                  className="text-sm font-medium text-ink-900 dark:text-ink-50 hover:underline truncate"
                >
                  {p.name}
                </Link>
                {p.model_id && (
                  <span className="ml-2 text-xs text-ink-500 dark:text-ink-400 font-mono">{p.model_id}</span>
                )}
                {p.description && (
                  <p className="text-xs text-ink-500 dark:text-ink-400 mt-0.5 truncate">{p.description}</p>
                )}
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Link to={registryHref(p)} className="btn-ghost text-xs">
                {t('runDetail.openInRegistry')}
              </Link>
              {canWrite && (
                <button type="button" className="btn-primary text-sm" onClick={() => setDeployTarget(p)}>
                  {t('runDetail.deploy')}
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {deployTarget && (
        <DeployFromPipelineDialog
          open
          onClose={() => setDeployTarget(null)}
          pipelineId={deployTarget.id}
          pipelineName={deployTarget.name}
          workspaceId={deployTarget.workspace_id}
        />
      )}
    </section>
  );
}
