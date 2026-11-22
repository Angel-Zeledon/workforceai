/**
 * /workspaces/:wsId/projects/:projectId - project Overview.
 *
 * Layout (navigation spec 2.6):
 *   - PageHeader v2: the next workflow step is the one primary action;
 *     Notebooks, Analyses and Members live in the Tools overflow menu.
 *   - FlowStepper (data -> pipeline -> train -> compare -> deploy ->
 *     monitor) whose states come from real API counts.
 *   - Recent runs and recent pipelines cards.
 *
 * Experiments, Data and Members are no longer tabs: runs have their own
 * section, data is workspace-scoped and members open in a dialog. Create
 * actions are hidden for read-only (viewer) members; the API refuses them
 * anyway.
 */

import { useMemo, useState } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowRight, BookOpen, FlaskConical, GitBranch, Play, Users } from 'lucide-react';
import {
  dataSourcesApi,
  deploymentsApi,
  experimentsApi,
  pipelineSpecsApi,
  projectsApi,
  runsApi,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { Run } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { FlowStepper } from '@/components/FlowStepper';
import { deriveFlow, type FlowStepKey } from '@/components/flowSteps';
import { ProjectMembersSection } from '@/components/ProjectMembersSection';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader, type HeaderAction } from '@/components/ui/PageHeader';
import type { MenuEntry } from '@/components/ui/OverflowMenu';
import { displayExperimentName } from '@/nav/routes';
import { formatDate } from '@/i18n/format';

/** Fan-out cap: the newest experiments are enough for "recent" and the counts. */
const MAX_EXPERIMENTS = 25;
const RECENT = 5;

const STATUS_PILL: Record<string, string> = {
  succeeded: 'pill-success',
  running: 'pill-accent',
  queued: 'pill-neutral',
  failed: 'pill-danger',
  cancelled: 'pill-warn',
};
const STATUS_KEY = {
  succeeded: 'overview.status.succeeded',
  running: 'overview.status.running',
  queued: 'overview.status.queued',
  failed: 'overview.status.failed',
  cancelled: 'overview.status.cancelled',
} as const;

function byNewest<T extends { created_at: string }>(a: T, b: T) {
  return b.created_at.localeCompare(a.created_at);
}

export function ProjectDetail() {
  const { t } = useTranslation('workspaces');
  const { wsId = '', projectId = '' } = useParams<{
    wsId: string;
    projectId: string;
  }>();
  const [membersOpen, setMembersOpen] = useState(false);

  const project = useQuery({
    queryKey: ['projects', wsId, projectId],
    queryFn: () => projectsApi.get(wsId, projectId),
    enabled: !!wsId && !!projectId,
  });
  const experiments = useQuery({
    queryKey: ['experiments', projectId],
    queryFn: () => experimentsApi.list(projectId),
    enabled: !!projectId,
  });
  const specs = useQuery({
    queryKey: ['pipeline-specs', projectId],
    queryFn: () => pipelineSpecsApi.listForProject(projectId),
    enabled: !!projectId,
  });
  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const deployments = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
  });

  // Experiments that have at least one run (run_stats is authoritative).
  const withRuns = useMemo(
    () =>
      [...(experiments.data ?? [])]
        .sort(byNewest)
        .filter((e) => (e.run_stats?.total ?? 0) > 0)
        .slice(0, MAX_EXPERIMENTS),
    [experiments.data],
  );
  const runQueries = useQueries({
    queries: withRuns.map((e) => ({
      queryKey: ['runs', 'for-experiment', e.id],
      queryFn: () => runsApi.listForExperiment(e.id),
    })),
  });
  const runsLoading = runQueries.some((q) => q.isLoading);
  const runsStamp = runQueries.map((q) => q.dataUpdatedAt).join(',');
  const allRuns = useMemo(() => {
    const rows: Run[] = [];
    runQueries.forEach((q) => rows.push(...(q.data ?? [])));
    return rows.sort(byNewest);
    // runQueries is a new array each render; the stamp tracks its content.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runsStamp]);
  const experimentName = useMemo(
    () => new Map((experiments.data ?? []).map((e) => [e.id, e.name])),
    [experiments.data],
  );

  const readOnly = project.data?.my_role === 'viewer';
  const base = `/workspaces/${wsId}/projects/${projectId}`;
  const studioHref = `${base}/pipeline-studio`;
  const dataHref = `/workspaces/${wsId}/datasets?project=${projectId}`;

  const loadError = experiments.error ?? specs.error ?? dataSources.error ?? deployments.error;
  const ready =
    !!experiments.data && !!specs.data && !!dataSources.data && !!deployments.data && !runsLoading;

  // Real counts only. Run totals come from the experiments' run_stats; the
  // per-run facts (leaderboard, deployments by run) come from the run lists.
  const model = useMemo(() => {
    if (!ready) return null;
    const runIds = new Set(allRuns.map((r) => r.id));
    const projectDeployments = (deployments.data ?? []).filter(
      (d) => d.run_id !== null && runIds.has(d.run_id) && d.status !== 'archived',
    );
    const compared = allRuns.filter(
      (r) => r.status === 'succeeded' && (r.leaderboard?.length ?? 0) > 0,
    );
    const flow = deriveFlow({
      datasets: dataSources.data?.length ?? 0,
      pipelines: specs.data?.length ?? 0,
      runs: (experiments.data ?? []).reduce((n, e) => n + (e.run_stats?.total ?? 0), 0),
      comparedRuns: compared.length,
      deployments: projectDeployments.length,
      servingDeployments: projectDeployments.filter((d) => d.inference_count > 0).length,
    });
    return {
      flow,
      bestRun: compared[0] ?? null,
      inFlight: allRuns.find((r) => r.status === 'running' || r.status === 'queued') ?? null,
      deployment: projectDeployments[0] ?? null,
      latestSpec: [...(specs.data ?? [])].sort(byNewest)[0] ?? null,
    };
  }, [ready, allRuns, deployments.data, dataSources.data, specs.data, experiments.data]);

  const trainHref = model?.latestSpec ? `${studioHref}/${model.latestSpec.id}` : studioHref;
  const hrefs: Partial<Record<FlowStepKey, string>> = {
    data: dataHref,
    pipeline: studioHref,
    train: trainHref,
    compare: model?.bestRun ? `/runs/${model.bestRun.id}?tab=leaderboard` : undefined,
    deploy: model?.bestRun ? `/runs/${model.bestRun.id}?tab=leaderboard` : undefined,
    monitor: model?.deployment ? `/deployments/${model.deployment.id}` : undefined,
  };

  /** The next step as the page's one primary action (hidden when it needs edit rights we lack). */
  let primary: HeaderAction | undefined;
  if (model) {
    const edit = !readOnly;
    switch (model.flow.next) {
      case 'data':
        primary = edit ? { label: t('flow.primary.data'), icon: ArrowRight, to: dataHref } : undefined;
        break;
      case 'pipeline':
        primary = edit ? { label: t('flow.primary.pipeline'), icon: GitBranch, to: studioHref } : undefined;
        break;
      case 'train':
        primary = edit ? { label: t('flow.primary.train'), icon: Play, to: trainHref } : undefined;
        break;
      case 'compare':
        primary = model.inFlight
          ? { label: t('flow.primary.watch'), icon: Play, to: `/runs/${model.inFlight.id}` }
          : edit
            ? { label: t('flow.primary.trainAgain'), icon: Play, to: trainHref }
            : undefined;
        break;
      case 'deploy':
        primary =
          model.bestRun && edit
            ? { label: t('flow.primary.deploy'), icon: ArrowRight, to: `/runs/${model.bestRun.id}?tab=leaderboard` }
            : undefined;
        break;
      case 'monitor':
        primary = model.deployment
          ? { label: t('flow.primary.monitor'), icon: ArrowRight, to: `/deployments/${model.deployment.id}` }
          : undefined;
        break;
      default:
        primary = edit
          ? { label: t('flow.primary.trainAgain'), icon: Play, to: trainHref }
          : { label: t('flow.primary.allRuns'), icon: ArrowRight, to: `${base}/runs` };
    }
  }

  const tools: MenuEntry[] = [
    { type: 'heading', label: t('project.tools') },
    { label: t('project.notebooks'), icon: BookOpen, to: `${base}/notebooks` },
    { label: t('project.analyses'), icon: FlaskConical, to: `${base}/analyses` },
    { type: 'separator' },
    { label: t('project.membersAccess'), icon: Users, onSelect: () => setMembersOpen(true) },
  ];

  const recentRuns = allRuns.slice(0, RECENT);
  const recentSpecs = [...(specs.data ?? [])].sort(byNewest).slice(0, RECENT);

  return (
    <div className="space-y-5">
      <PageHeader
        title={project.data?.name ?? t('states.loading', { ns: 'common' })}
        status={readOnly ? <span className="pill-neutral">{t('project.readOnly')}</span> : undefined}
        meta={
          project.data && (project.data.description || project.data.tags.length > 0) ? (
            <>
              {project.data.description ? <span>{project.data.description}</span> : null}
              {project.data.tags.map((tag) => (
                <span key={tag} className="kbd">
                  {tag}
                </span>
              ))}
            </>
          ) : undefined
        }
        primary={primary}
        overflow={tools}
      />

      {loadError ? (
        <div role="alert" className="card text-sm text-danger-600">
          {errorMessage(loadError)}
        </div>
      ) : !model ? (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      ) : (
        <>
          <FlowStepper steps={model.flow.steps} hrefs={hrefs} />
          {model.flow.next ? (
            <p className="text-[12.5px] text-ink-500">
              {t('flow.nextStep')}{' '}
              <b className="font-medium text-accent-600 dark:text-accent-400">
                {t(`flow.steps.${model.flow.next}`)}
              </b>
            </p>
          ) : null}

          <div className="grid gap-4 lg:grid-cols-2">
            <Card
              header={
                <>
                  <span className="flex-1">{t('overview.recentRuns')}</span>
                  <Link
                    to={`${base}/runs`}
                    className="text-xs font-normal text-accent-600 hover:underline dark:text-accent-400"
                  >
                    {t('overview.allRuns')}
                  </Link>
                </>
              }
            >
              {recentRuns.length === 0 ? (
                <EmptyState
                  icon={Play}
                  title={t('overview.runsEmptyTitle')}
                  description={t('overview.runsEmptyBody')}
                  action={readOnly ? undefined : { label: t('overview.openPipelines'), to: studioHref }}
                />
              ) : (
                <ul className="-my-1 divide-y divide-[#f1f1f3] dark:divide-ink-800">
                  {recentRuns.map((r) => (
                    <li key={r.id}>
                      <Link
                        to={`/runs/${r.id}`}
                        className="flex items-center justify-between gap-3 py-2 text-sm hover:text-accent-600"
                      >
                        <span className="min-w-0">
                          <span className="block truncate font-medium text-ink-900 dark:text-ink-50">
                            {displayExperimentName(experimentName.get(r.experiment_id) ?? r.id.slice(0, 6))}
                          </span>
                          <span className="block text-xs text-ink-500">{formatDate(r.created_at, 'date')}</span>
                        </span>
                        <span className={`${STATUS_PILL[r.status] ?? 'pill-neutral'} shrink-0`}>
                          {t(STATUS_KEY[r.status] ?? 'overview.status.queued')}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card
              header={
                <>
                  <span className="flex-1">{t('overview.recentPipelines')}</span>
                  <Link
                    to={studioHref}
                    className="text-xs font-normal text-accent-600 hover:underline dark:text-accent-400"
                  >
                    {t('overview.allPipelines')}
                  </Link>
                </>
              }
            >
              {recentSpecs.length === 0 ? (
                <EmptyState
                  icon={GitBranch}
                  title={t('overview.pipelinesEmptyTitle')}
                  description={t('overview.pipelinesEmptyBody')}
                  action={readOnly ? undefined : { label: t('flow.primary.pipeline'), to: studioHref }}
                />
              ) : (
                <ul className="-my-1 divide-y divide-[#f1f1f3] dark:divide-ink-800">
                  {recentSpecs.map((s) => (
                    <li key={s.id}>
                      <Link
                        to={`${studioHref}/${s.id}`}
                        className="flex items-center justify-between gap-3 py-2 text-sm hover:text-accent-600"
                      >
                        <span className="min-w-0">
                          <span className="block truncate font-medium text-ink-900 dark:text-ink-50">{s.name}</span>
                          <span className="block text-xs text-ink-500">
                            {t('overview.pipelineMeta', { version: s.version, count: s.steps.length })}
                          </span>
                        </span>
                        <span className="shrink-0 text-xs tabular-nums text-ink-500">
                          {formatDate(s.created_at, 'date')}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}

      <Dialog
        open={membersOpen}
        onClose={() => setMembersOpen(false)}
        title={t('project.membersAccess')}
        size="xl"
      >
        <ProjectMembersSection workspaceId={wsId} projectId={projectId} />
      </Dialog>
    </div>
  );
}
