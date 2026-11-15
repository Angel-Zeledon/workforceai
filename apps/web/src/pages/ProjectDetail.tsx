/**
 * /workspaces/:wsId/projects/:projectId — project detail.
 *
 * Layout:
 *   - Breadcrumb + project header with primary "New experiment" CTA.
 *   - Tabs: Experiments (default, paginated), Data sources (CSVs
 *     available to experiments here) and Members (project roles).
 *   - Create actions are hidden for read-only (viewer) members; the API
 *     refuses them anyway.
 *
 * Data sources are workspace-scoped at the data layer, but conceptually
 * they "live" inside a project — uploads happen from this page so users
 * don't have to context-switch to a workspace settings screen first.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Check, X } from 'lucide-react';
import { experimentsApi, projectsApi, workspacesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { BackButton } from '@/components/BackButton';
import { DataSourcesSection } from '@/components/DataSourcesSection';
import { ProjectMembersSection } from '@/components/ProjectMembersSection';
import type { RunStats } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDate } from '@/i18n/format';

export function ProjectDetail() {
  const { t } = useTranslation('workspaces');
  const { wsId = '', projectId = '' } = useParams<{
    wsId: string;
    projectId: string;
  }>();

  const ws = useQuery({
    queryKey: ['workspaces', wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });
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

  const [tab, setTab] = useState<'experiments' | 'data' | 'members'>('experiments');
  // Unknown until loaded: keep actions visible so editors see no flicker.
  const readOnly = project.data?.my_role === 'viewer';
  const [rawPage, setPage] = useState(0);
  const page = clampPage(rawPage, experiments.data?.length ?? 0);

  return (
    <div className="space-y-5">
      {/* ─── Header ──────────────────────────────────────────── */}
      <PageHeader
        title={project.data?.name ?? t('states.loading', { ns: 'common' })}
        subtitle={
          <>
            {readOnly && (
              <span className="pill-neutral mr-2 align-middle">{t('project.readOnly')}</span>
            )}
            {project.data?.description}
            {project.data && project.data.tags.length > 0 && (
              <span className="ml-2 inline-flex flex-wrap gap-1 align-middle">
                {project.data.tags.map((tag) => (
                  <span key={tag} className="kbd">
                    {tag}
                  </span>
                ))}
              </span>
            )}
          </>
        }
        breadcrumb={
          <>
            <BackButton />
            <nav className="text-xs text-ink-500">
          <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
            {t('detail.breadcrumb')}
          </Link>
          <span className="mx-1.5 text-ink-300">/</span>
          <Link
            to={`/workspaces/${wsId}`}
            className="hover:text-ink-900 dark:hover:text-ink-50"
          >
            {ws.data?.name ?? '…'}
          </Link>
          <span className="mx-1.5 text-ink-300">/</span>
          <span className="text-ink-700 dark:text-ink-300">
            {project.data?.name ?? '…'}
          </span>
        </nav>
          </>
        }
        actions={
          <>
            <Link
              to={`/workspaces/${wsId}/projects/${projectId}/analyses`}
              className="btn-secondary"
              title={t('project.analysesHint')}
            >
              {t('project.analyses')}
            </Link>
            <Link
              to={`/workspaces/${wsId}/projects/${projectId}/notebooks`}
              className="btn-secondary"
              title={t('project.notebooksHint')}
            >
              {t('project.notebooks')}
            </Link>
            <Link
              to={`/workspaces/${wsId}/projects/${projectId}/pipeline-studio`}
              className="btn-secondary"
              title={t('project.studioHint')}
            >
              {t('project.studio')}
            </Link>
            {!readOnly && (
              <Link
                to={`/workspaces/${wsId}/projects/${projectId}/experiments/new`}
                className="btn-primary"
              >
                <PlusIcon />
                {t('project.newExperiment')}
              </Link>
            )}
          </>
        }
      />

      <Tabs
        aria-label={t('project.tabsAria')}
        value={tab}
        onChange={setTab}
        tabs={[
          { value: 'experiments', label: t('project.tabExperiments'), badge: experiments.data?.length },
          { value: 'data', label: t('project.tabDataSources') },
          { value: 'members', label: t('project.tabMembers') },
        ]}
      >
        {tab === 'data' && <DataSourcesSection workspaceId={wsId} />}
        {tab === 'members' && (
          <ProjectMembersSection workspaceId={wsId} projectId={projectId} />
        )}

        {tab === 'experiments' && (
        <section>

          {experiments.isLoading && (
            <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
          )}
          {experiments.error && (
            <div className="card text-sm text-danger-600">
              {errorMessage(experiments.error)}
            </div>
          )}

          {experiments.data && experiments.data.length === 0 && (
            <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-10 text-center">
              <div className="mx-auto h-10 w-10 rounded-lg bg-ink-100 dark:bg-ink-800 text-ink-500 flex items-center justify-center mb-3">
                <BeakerIcon />
              </div>
              <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
                {t('project.emptyTitle')}
              </h2>
              <p className="mt-1.5 text-sm text-ink-500 max-w-sm mx-auto">
                {readOnly ? t('project.emptyBodyReadOnly') : t('project.emptyBody')}
              </p>
              {!readOnly && (
              <Link
                to={`/workspaces/${wsId}/projects/${projectId}/experiments/new`}
                className="btn-primary mt-5 inline-flex"
              >
                <PlusIcon />
                {t('project.emptyCta')}
              </Link>
              )}
            </div>
          )}

          {experiments.data && experiments.data.length > 0 && (
            <ul className="rounded-xl bg-white dark:bg-ink-900 border border-ink-200 dark:border-ink-800 shadow-soft-1 divide-y divide-ink-100 dark:divide-ink-800">
              {paginate(experiments.data, page).map((e) => (
                <li key={e.id}>
                  <Link
                    to={`/workspaces/${wsId}/projects/${projectId}/experiments/${e.id}`}
                    className="px-4 py-3 flex items-center justify-between gap-3 hover:bg-ink-50 dark:hover:bg-ink-950/40 transition-colors"
                  >
                    <div className="min-w-0 flex items-center gap-3">
                      <span className="h-8 w-8 rounded-md bg-ink-100 dark:bg-ink-800 text-ink-500 flex items-center justify-center shrink-0">
                        <BeakerIcon />
                      </span>
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-ink-900 dark:text-ink-50 truncate">
                          {e.name}
                        </p>
                        <p className="mt-0.5 text-xs text-ink-500 truncate">
                          <span className="pill-neutral mr-1.5">{t(`tasks.${e.task}`, { defaultValue: e.task })}</span>
                          {e.target && (
                            <>
                              {t('project.targetLabel')}{' '}
                              <span className="font-mono">{e.target}</span>
                            </>
                          )}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-3 shrink-0">
                      <RunStatsChip stats={e.run_stats} />
                      <span className="text-xs text-ink-500 dark:text-ink-400 tabular-nums">
                        {formatDate(e.created_at, 'date')}
                      </span>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {experiments.data && (
            <Pagination
              page={page}
              total={experiments.data.length}
              onPage={setPage}
              className="mt-2"
            />
          )}
        </section>
        )}
      </Tabs>
    </div>
  );
}

const stroke = {
  width: '14',
  height: '14',
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: '1.75',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};
const PlusIcon = () => (
  <svg {...stroke}>
    <path d="M12 5v14" />
    <path d="M5 12h14" />
  </svg>
);
const BeakerIcon = () => (
  <svg {...stroke}>
    <path d="M9 3h6" />
    <path d="M10 3v8L4 21h16L14 11V3" />
  </svg>
);

// ─── Run-stats chip ──────────────────────────────────────────────
//
// Compact health summary surfaced on every experiment row so users can
// tell at a glance which experiments are healthy / stalled / failing
// without drilling into each one. Three visual states:
//   - No runs yet → muted "no runs" pill.
//   - Activity in flight → accent dot + "running" pill (overrides others).
//   - Otherwise → pass/fail counters; tone matches the latest run so the
//     row instantly reads as "all good" (green), "had failures" (red),
//     or "cancelled" (warn).

function RunStatsChip({ stats }: { stats: RunStats | undefined }) {
  const { t } = useTranslation('workspaces');
  if (!stats || stats.total === 0) {
    return (
      <span className="pill-neutral text-[10px] uppercase tracking-wide">
        {t('project.runStats.noRuns')}
      </span>
    );
  }
  const inFlight = stats.running + stats.queued;
  if (inFlight > 0) {
    return (
      <span
        className="inline-flex items-center gap-1.5 pill-accent text-[10px] uppercase tracking-wide"
        title={t('project.runStats.inFlightHint', { running: stats.running, queued: stats.queued })}
      >
        <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent-500 animate-pulse" />
        {t('project.runStats.running')}
      </span>
    );
  }

  // Steady-state: tone follows latest run status; counters tell the whole story.
  const last = stats.last_status;
  const toneClass =
    last === 'failed'
      ? 'pill-danger'
      : last === 'cancelled'
        ? 'pill-warn'
        : 'pill-success';
  const tooltip = [
    t('project.runStats.total', { count: stats.total }),
    stats.succeeded > 0 ? t('project.runStats.succeeded', { count: stats.succeeded }) : null,
    stats.failed > 0 ? t('project.runStats.failed', { count: stats.failed }) : null,
    stats.cancelled > 0 ? t('project.runStats.cancelled', { count: stats.cancelled }) : null,
  ]
    .filter(Boolean)
    .join(' · ');
  return (
    <span
      className={`${toneClass} text-[10px] uppercase tracking-wide inline-flex items-center gap-1.5 tabular-nums`}
      title={tooltip}
    >
      {stats.succeeded > 0 && (
        <span className="inline-flex items-center gap-0.5">
          <Check className="h-3 w-3" aria-hidden />
          <span aria-hidden>{stats.succeeded}</span>
          <span className="sr-only">{t('project.runStats.succeeded', { count: stats.succeeded })}</span>
        </span>
      )}
      {stats.failed > 0 && (
        <span className={`inline-flex items-center gap-0.5 ${stats.succeeded > 0 ? 'opacity-90' : ''}`}>
          <X className="h-3 w-3" aria-hidden />
          <span aria-hidden>{stats.failed}</span>
          <span className="sr-only">{t('project.runStats.failed', { count: stats.failed })}</span>
        </span>
      )}
      {stats.succeeded === 0 && stats.failed === 0 && stats.cancelled > 0 && (
        <span>{t('project.runStats.cancelledCount', { count: stats.cancelled })}</span>
      )}
    </span>
  );
}
