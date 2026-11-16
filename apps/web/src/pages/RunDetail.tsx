/**
 * /runs/:runId — dedicated run detail screen.
 *
 * Three concerns:
 *  1. Status header + actions (cancel if pending, promote if succeeded).
 *  2. Live event stream (WebSocket) + leaderboard (when available).
 *  3. Config snapshot — exactly what was submitted, for reproducibility.
 *
 * Polls the run row every 2s while status is queued/running, so the header
 * + leaderboard stay fresh even if the WebSocket drops. Once the run is
 * terminal, polling stops.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { pipelinesApi, runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { BackButton } from '@/components/BackButton';
import { EventLogDrawer } from '@/components/EventLogDrawer';
import { RunExplainerCard } from '@/components/RunExplainerCard';
import { FailureDebuggerCard } from '@/components/FailureDebuggerCard';
import { TrialsCard } from '@/components/TrialsCard';
import { RunRunningCard } from '@/components/RunRunningCard';
import { WorkerLoadCard } from '@/components/WorkerLoadCard';
import { effectiveRunTab, runTabs } from './runDetail.helpers';
import { TrainingChart } from '@/components/TrainingChart';
import { DeployFromPipelineDialog } from '@/components/DeployFromPipelineDialog';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useEffect, useState } from 'react';
import type { Run, Pipeline } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { CommentsPanel } from '@/components/CommentsPanel';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { Tabs } from '@/components/ui/Tabs';
import { formatDuration, formatInteger } from '@/i18n/format';

const STATUS_PILL: Record<string, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
  cancelled: 'pill-warn',
};

function isPending(r: Run | undefined): boolean {
  return !!r && (r.status === 'queued' || r.status === 'running');
}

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

  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
    refetchInterval: (q) => (isPending(q.state.data) ? 2000 : false),
  });

  const cancel = useMutation({
    mutationFn: () => runsApi.cancel(runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs', runId] }),
  });

  const r = run.data;
  // Viewers of the project see the run but not the actions that change it.
  const { canEdit } = useProjectAccess(r?.project_id);
  const snapshot = (r?.snapshot ?? {}) as Record<string, unknown>;
  const snapshotEntries = Object.entries(snapshot);
  const [userTab, setTab] = useState<string | null>(null);
  const tabDefs = [
    ...runTabs(r?.status, !!r?.workspace_id, snapshotEntries.length),
    { value: 'comments', label: 'runDetail.tabs.comments' as const },
  ];
  const tab = effectiveRunTab(userTab, tabDefs, r?.status);
  const tabs = tabDefs.map((d) => ({ ...d, label: t(d.label) }));
  const statusKey = r?.status
    ? (RUN_STATUS as Record<string, RunStatusKey | undefined>)[r.status]
    : undefined;

  // Event log drawer state — auto-opens once when the run starts running
  // so users see live activity without having to discover the button.
  // Open the drawer on the very first render when ``?log=1`` is in the
  // URL — callers from TrialDetail (tune / ensemble submit) navigate
  // here with that flag so the user immediately sees their action's
  // events stream into the run's log without having to click anything.
  const [searchParams, setSearchParams] = useSearchParams();
  const [logOpen, setLogOpen] = useState(
    () => searchParams.get('log') === '1',
  );
  const [autoOpened, setAutoOpened] = useState(false);
  useEffect(() => {
    if (r && !autoOpened && r.status === 'running') {
      setAutoOpened(true);
      setLogOpen(true);
    }
  }, [r, autoOpened]);
  // Strip the ``?log=1`` flag from the URL once we've consumed it so
  // subsequent navigations don't reopen the drawer.
  useEffect(() => {
    if (searchParams.get('log') === '1') {
      const next = new URLSearchParams(searchParams);
      next.delete('log');
      setSearchParams(next, { replace: true });
    }
    // run once on mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t('runDetail.title')}
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-2 align-middle">
            {r?.status && (
              <span className={`${STATUS_PILL[r.status] ?? 'pill-neutral'} capitalize`}>
                {statusKey ? t(statusKey) : r.status}
              </span>
            )}
            {r?.duration_ms != null && (
              <span>
                <Trans
                  t={t}
                  i18nKey="runDetail.ranFor"
                  values={{ duration: formatDuration(r.duration_ms) }}
                  components={{ d: <span className="font-mono text-ink-700 dark:text-ink-300" /> }}
                />
              </span>
            )}
          </span>
        }
        breadcrumb={
          <>
            <BackButton />
            <nav className="text-xs text-ink-500 dark:text-ink-400">
          <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
            {t('items.workspaces', { ns: 'nav' })}
          </Link>
          <span className="mx-1.5 text-ink-300">/</span>
          <span className="text-ink-700 dark:text-ink-300 font-mono">
            {t('runDetail.breadcrumb', { id: runId })}
          </span>
        </nav>
          </>
        }
        actions={
          <>
            <button
              type="button"
              className="btn-secondary inline-flex items-center gap-2"
              onClick={() => setLogOpen(true)}
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
              >
                <path d="M4 6h16M4 12h16M4 18h10" />
              </svg>
              {t('eventStream.title')}
              {r && isPending(r) && (
                <span className="ml-0.5 inline-flex h-1.5 w-1.5 rounded-full bg-accent-500 animate-pulse motion-reduce:animate-none" />
              )}
            </button>
            {r?.status === 'succeeded' && (
              <Link
                to={`/runs/${runId}/model-card`}
                className="btn-secondary"
                title={t('runDetail.bestTrialHint')}
              >
                {t('runDetail.bestTrial')}
              </Link>
            )}
            {r?.status === 'succeeded' &&
              ((r.snapshot ?? {}) as Record<string, unknown>).task === 'time_series' && (
                <Link to={`/runs/${runId}/forecast`} className="btn-secondary">
                  {t('runDetail.forecastWorkbench')}
                </Link>
              )}
            {r && isPending(r) && canEdit && (
              <button
                className="btn-danger"
                onClick={() => cancel.mutate()}
                disabled={cancel.isPending}
              >
                {cancel.isPending ? t('runDetail.cancelling') : t('actions.cancel', { ns: 'common' })}
              </button>
            )}
          </>
        }
      />
      {r?.error && (
        <pre className="card text-xs whitespace-pre-wrap text-danger-600 dark:text-danger-500">
          {r.error}
        </pre>
      )}
      {run.error && <p className="error">{errorMessage(run.error)}</p>}
      {cancel.error && <p className="error">{errorMessage(cancel.error)}</p>}

      <Tabs
        aria-label={t('runDetail.sectionsAria')}
        value={tab}
        onChange={setTab}
        tabs={tabs}
      >
        {tab === 'results' && (
        <div className="space-y-5">
        {/* ────────── While pending: animated progress card */}
        {r && isPending(r) && (
          <RunRunningCard
            runId={runId}
            status={r.status as 'queued' | 'running'}
            startedAt={r.started_at ?? r.created_at}
          />
        )}

        {/* ────────── Live worker load — per-trial status grid + ETA.
             Renders while trials are in flight AND after they finish so
             the user has a summary of per-trial timings. */}
        {runId && <WorkerLoadCard runId={runId} runIsTerminal={!!r && !isPending(r)} />}

        {/* ────────── Live training chart — per-trial primary metric
             as the engine emits ``model.created`` events. */}
        {runId && <TrainingChart runId={runId} />}

        {/* ────────── Trials / leaderboard — succeeded runs */}
        {r?.status === 'succeeded' && runId && (
          <TrialsCard
            runId={runId}
            canEdit={canEdit}
            onActionSubmitted={() => setLogOpen(true)}
          />
        )}

        </div>
        )}

        {tab === 'insights' && (
        <div className="space-y-5">
        {r?.status === 'succeeded' && runId && <RunExplainerCard runId={runId} />}
        {r?.status === 'failed' && runId && <FailureDebuggerCard runId={runId} />}
        </div>
        )}

        {/* ────────── Snapshot */}
        {tab === 'request' && (
        <section>
          <h2 className="h-section">{t('runDetail.tabs.request')}</h2>
          <p className="text-xs text-ink-500 dark:text-ink-400 mb-3">{t('runDetail.snapshotHint')}</p>
          {snapshotEntries.length === 0 ? (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('runDetail.snapshotEmpty')}</p>
          ) : (
            <dl className="card divide-y divide-ink-100 dark:divide-ink-800 p-0">
              {snapshotEntries.map(([k, v]) => (
                <div
                  key={k}
                  className="grid grid-cols-3 gap-4 px-4 py-2.5 text-sm"
                >
                  <dt className="text-ink-500 dark:text-ink-400 font-mono text-xs col-span-1 truncate">
                    {k}
                  </dt>
                  <dd className="text-ink-900 dark:text-ink-50 font-mono text-xs col-span-2 break-all">
                    {v == null
                      ? <span className="text-ink-500 dark:text-ink-400">—</span>
                      : typeof v === 'object'
                        ? JSON.stringify(v)
                        : String(v)}
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </section>
        )}

        {/* ────────── Promoted pipelines (when any) — sits below the
            request snapshot since it's a downstream artifact, not part of
            the run's own state. */}
        {tab === 'comments' && runId && (
          <CommentsPanel target="run" targetId={runId} projectId={r?.project_id} />
        )}

        {tab === 'promoted' && r?.status === 'succeeded' && r.workspace_id && (
          <PromotedPipelinesSection runId={runId} workspaceId={r.workspace_id} />
        )}
      </Tabs>

      {/* ────────── Event log drawer — slides in from the right. */}
      <EventLogDrawer
        runId={runId}
        open={logOpen}
        onClose={() => setLogOpen(false)}
      />
    </div>
  );
}

// ─── Promoted pipelines for this run ─────────────────────────────

function PromotedPipelinesSection({
  runId,
  workspaceId,
}: {
  runId: string;
  workspaceId: string;
}) {
  const { t } = useTranslation('runs');
  const list = useQuery({
    queryKey: ['pipelines', 'by-workspace', workspaceId],
    queryFn: () => pipelinesApi.list(workspaceId),
    enabled: !!workspaceId,
    staleTime: 30_000,
  });
  const fromThisRun = (list.data ?? []).filter(
    (p) => p.origin_run_id === runId,
  );

  const [deployTarget, setDeployTarget] = useState<Pipeline | null>(null);
  const { canWrite } = useWorkspaceAccess(workspaceId);

  if (list.isPending) return null;
  if (fromThisRun.length === 0) {
    return (
      <section>
        <h2 className="h-section mb-3">{t('runDetail.tabs.promoted')}</h2>
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 px-6 py-8 text-center">
          <p className="text-sm text-ink-500 dark:text-ink-400">
            <Trans
              t={t}
              i18nKey="runDetail.promotedEmpty"
              components={{ b: <span className="font-medium" /> }}
            />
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
          <li
            key={p.id}
            className="px-4 py-3 flex items-center justify-between gap-3 flex-wrap"
          >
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
                  <span className="ml-2 text-xs text-ink-500 dark:text-ink-400 font-mono">
                    {p.model_id}
                  </span>
                )}
                {p.description && (
                  <p className="text-xs text-ink-500 dark:text-ink-400 mt-0.5 truncate">
                    {p.description}
                  </p>
                )}
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Link to={registryHref(p)} className="btn-ghost text-xs">
                {t('runDetail.openInRegistry')}
              </Link>
              {canWrite && (
                <button
                  type="button"
                  className="btn-primary text-sm"
                  onClick={() => setDeployTarget(p)}
                >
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
