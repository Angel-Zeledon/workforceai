/**
 * /runs/:runId — the run page (spec 2.2 / 2.4): one header and URL tabs
 *
 *   Leaderboard  best model, ranked trials, Blend / Stack / Compare picks
 *   Compare      two trials side by side (`&a=<trial>&b=<trial>`)
 *   Diff         what changed against another run of the experiment (`?tab=diff`)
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

import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { useEffect, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom';
import { LineageToggle } from '@/components/lineage/LineageToggle';
import { Trans, useTranslation } from 'react-i18next';
import { BookMarked, Download, FileArchive, FileText, ListTree, Rocket, RotateCcw, Workflow } from 'lucide-react';
import { modelsZipFilename, modelsZipPath } from '@/api/downloads';
import { pipelineSpecsApi, runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { imageRunInfo } from '@/api/imageEndpoints';
import { textRunInfo } from '@/api/textEndpoints';
import { TextResultsPanel } from '@/components/text/TextResultsPanel';
import { ImageResultsPanel } from '@/components/images/ImageResultsPanel';
import { CommentsPanel } from '@/components/CommentsPanel';
import { PromotedPipelinesSection, RegisterBestDialog } from '@/components/RunExtras';
import { Dialog } from '@/components/Dialog';
import { EventLogDrawer } from '@/components/EventLogDrawer';
import { useModelFormats } from '@/hooks/useModelDownload';
import { useOnnxSupport } from '@/hooks/useOnnxSupport';
import { RunExplainerCard } from '@/components/RunExplainerCard';
import { RunScaleBanner } from '@/components/scale/RunScaleBanner';
import { RunTrainingPanel } from '@/components/RunTrainingPanel';
import { DeployExportPanel } from '@/components/deploy/DeployExportPanel';
import { Button } from '@/components/ui/Button';
import type { MenuEntry } from '@/components/ui/OverflowMenu';
import { PageHeader, type HeaderAction } from '@/components/ui/PageHeader';
import { Tabs, type TabItem } from '@/components/ui/Tabs';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { formatDateTime, formatDuration, formatInteger } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { openInPipelineHref } from '@/nav/runLinks';
import { useUrlTab } from '@/nav/useUrlTab';
import { useDownloads } from '@/state/downloads';
import { ForecastPanel } from './ForecastWorkbench';
import { RunLeaderboard } from './RunResults';
import { TrackedRunPage } from './TrackedRunPage';
import { TrialComparePanel } from './TrialCompare';
import { RunChartsPanel } from '@/components/charts/RunChartsPanel';
import { RunDiffPanel } from '@/components/rundiff/RunDiffPanel';
import {
  defaultRunTab,
  forecastSummary,
  isRunPending,
  useRunResults,
  type RunTabId,
} from './useRunResults';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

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

/**
 * `/runs/:runId`. A run of a pipeline has one home: that pipeline's Results step; old links,
 * e-mails and the API docs keep working through this redirect (query kept; `?log=1` becomes
 * `tab=log`). A run without a pipeline (quick train, API) keeps the run page.
 */
export function RunDetail() {
  const { t } = useTranslation('runs');
  const { runId = '' } = useParams<{ runId: string }>();
  const [searchParams] = useSearchParams();
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
    refetchInterval: (q) => (isRunPending(q.state.data?.status) ? 2000 : false),
  });
  const home = run.data ? openInPipelineHref(run.data) : null;
  // The pipeline can be gone (deleted): then the run keeps its own page.
  const spec = useQuery({
    queryKey: ['pipeline-specs', run.data?.pipeline_spec_id],
    queryFn: () => pipelineSpecsApi.get(run.data!.pipeline_spec_id!),
    enabled: !!home,
  });
  if (run.isLoading || (home && spec.isLoading)) {
    return <p className="py-6 text-sm text-ink-500 dark:text-ink-400">{t('runPage.loading')}</p>;
  }
  if (home && !spec.isError) {
    const rest = new URLSearchParams(searchParams);
    if (rest.get('log') === '1' && !rest.get('tab')) rest.set('tab', 'log');
    rest.delete('log');
    const tail = rest.toString();
    return <Navigate replace to={tail ? `${home}&${tail}` : home} />;
  }
  return <RunPage />;
}

/** The run page itself (runs that belong to no pipeline). */
export function RunPage() {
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

  // Photo classifiers get an extra view: the confusion matrix with the photos behind it.
  const isImageRun = !!imageRunInfo(r?.snapshot) && succeeded;
  const isTextRun = !!textRunInfo(r?.snapshot) && succeeded;
  const tabItems: TabItem<RunTabId>[] = [
    { value: 'leaderboard', label: t('runPage.tabs.leaderboard'), badge: items.length || undefined },
    { value: 'compare', label: t('runPage.tabs.compare') },
    { value: 'diff', label: t('runPage.tabs.diff') },
    { value: 'charts', label: t('runPage.tabs.charts') },
    ...(isImageRun ? [{ value: 'images' as const, label: t('runPage.tabs.images') }] : []),
    ...(isTextRun ? [{ value: 'text' as const, label: t('runPage.tabs.text') }] : []),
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
  // One cheap check for the best model, whose formats the header menu lists.
  const bestOnnx = useOnnxSupport(runId, best?.id ?? '', !!best?.has_artifact);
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

  // Runs logged from the user's own code have their own page (metrics over steps, params, files).
  if (r.source === 'code') return <TrackedRunPage runId={runId} />;

  const statusKey = (RUN_STATUS as Record<string, RunStatusKey | undefined>)[r.status];

  // ── Meta line: where the run came from, what it trained, when.
  const sourceHref = trainAgainPath;
  const source = spec.data ? (
    <Link to={sourceHref ? `${sourceHref}?step=results&run=${runId}` : '#'} className="text-accent-600 hover:underline dark:text-accent-400">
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
    target ? <WithHelp id="terms.target">{target}</WithHelp> : null,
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
    ? { label: t('runPage.trainAgain'), icon: RotateCcw, to: `${trainAgainPath}?step=train&run=${runId}` }
    : null;
  const eventLog: HeaderAction = {
    label: t('runPage.eventLog'),
    icon: FileText,
    onClick: () => setLogOpen(true),
  };
  const primary: HeaderAction | undefined = succeeded
    ? { label: data.unranked ? t('runPage.deployOne') : t('runPage.deployBest'),
        icon: Rocket,
        onClick: () => setDeployOpen(true) }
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
                  }, bestOnnx),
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
  const inPipeline = openInPipelineHref(r);
  const overflow: MenuEntry[] = [
    ...(inPipeline ? [{ label: t('runPage.openInPipeline'), icon: Workflow, to: inPipeline }] : []),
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
          <span className="inline-flex items-center gap-1">
            <span className={`${STATUS_PILL[r.status] ?? 'pill-neutral'} capitalize`}>
              {statusKey ? t(statusKey) : r.status}
            </span>
            <HelpTip id="runs.trialStatus" />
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
      {cancel.error && <ErrorBanner error={cancel.error} />}

      <div {...tab.panelProps} className="space-y-5">
        {tab.value === 'leaderboard' && (
          <>
            {succeeded && <RunScaleBanner runId={runId} bestTrial={best ? { id: best.id, model_id: best.model_id } : null} canEdit={canEdit} />}
            <RunLeaderboard data={data} onCompare={openCompare} />
            {succeeded && <RunExplainerCard runId={runId} />}
            {succeeded && r.workspace_id && (
              <PromotedPipelinesSection runId={runId} workspaceId={r.workspace_id} />
            )}
            {r.workspace_id && <LineageToggle wsId={r.workspace_id} kind="run" id={runId} />}
          </>
        )}
        {tab.value === 'compare' && <TrialComparePanel data={data} />}
        {tab.value === 'diff' && <RunDiffPanel runId={runId} experimentId={r.experiment_id} />}
        {tab.value === 'charts' && <RunChartsPanel data={data} />}
        {tab.value === 'images' && isImageRun && (
          <ImageResultsPanel
            runId={runId}
            defaultTrialId={best?.id}
            trials={items
              .filter((x) => x.status === 'succeeded' && x.has_artifact && !x.is_baseline)
              .map((x) => ({ id: x.id, label: data.nameOf(x) }))}
          />
        )}
        {tab.value === 'text' && isTextRun && (
          <TextResultsPanel
            runId={runId}
            defaultTrialId={best?.id}
            trials={items
              .filter((x) => x.status === 'succeeded' && x.has_artifact && !x.is_baseline)
              .map((x) => ({ id: x.id, label: data.nameOf(x) }))}
          />
        )}
        {tab.value === 'log' && (
          <RunTrainingPanel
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
        title={data.unranked ? t('runPage.deployOne') : t('runPage.deployBest')}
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
