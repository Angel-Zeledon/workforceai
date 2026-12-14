/**
 * /workspaces/:wsId/pipelines — pipelines across every project of the
 * workspace, with a project column and filter. The sidebar lands here when no
 * project can be picked for the user. Each project is read with the same
 * endpoint (and so the same authorization) as its own pipeline list.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';
import { useMemo } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { Workflow } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { pipelineSpecsApi, projectsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDate } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { useUrlState } from '@/nav/useUrlState';

export function WorkspacePipelines() {
  const { t } = useTranslation('studio');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { params, patch, page, setPage } = useUrlState();
  const projectId = params.get('project') ?? '';

  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: !!wsId,
    staleTime: 30_000,
  });
  const shown = useMemo(
    () => (projects.data ?? []).filter((p) => !projectId || p.id === projectId),
    [projects.data, projectId],
  );
  const lists = useQueries({
    queries: shown.map((p) => ({
      queryKey: ['pipeline-specs', p.id],
      queryFn: () => pipelineSpecsApi.listForProject(p.id),
    })),
  });

  const rows = shown
    .flatMap((p, i) => (lists[i]?.data ?? []).map((spec) => ({ spec, project: p })))
    .sort((a, b) => b.spec.created_at.localeCompare(a.spec.created_at));
  const failed = shown.filter((_, i) => lists[i]?.isError);
  const loading = projects.isLoading || lists.some((l) => l.isLoading);
  const current = clampPage(page, rows.length);

  return (
    <div className="space-y-6">
      <PageHeader
        title={<WithHelp id="analysis.pipeline">{t('workspaceList.title')}</WithHelp>}
        meta={t('workspaceList.subtitle')}
        secondary={[{ label: t('workspaceList.dagLink'), to: `/workspaces/${wsId}/orchestration` }]}
      />

      <HelpLabel help="workspace.project" label={<span className="muted small">{t('workspaceList.project')}</span>} className="field inline-flex flex-col">
        <select
          className="input"
          value={projectId}
          onChange={(e) => patch({ project: e.target.value, page: null })}
        >
          <option value="">{t('workspaceList.allProjects')}</option>
          {(projects.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </HelpLabel>

      {loading && (
        <div className="card text-sm text-ink-500 dark:text-ink-400">{t('states.loading', { ns: 'common' })}</div>
      )}
      {projects.error && <div className="card text-sm text-danger-600">{errorMessage(projects.error)}</div>}
      {failed.map((p) => (
        <div key={p.id} role="alert" className="card text-sm text-danger-600">
          {t('workspaceList.loadError', { name: p.name })}
        </div>
      ))}

      {!loading && projects.data && rows.length === 0 && failed.length === 0 && (
        <EmptyState
          icon={Workflow}
          title={t('workspaceList.emptyTitle')}
          description={t('workspaceList.emptyBody')}
          nextStep={{ label: t('workspaceList.emptyCta'), to: `/workspaces/${wsId}` }}
        />
      )}

      {rows.length > 0 && (
        <Card className="overflow-hidden">
          <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
            {paginate(rows, current).map(({ spec, project }) => (
              <li
                key={spec.id}
                className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-3 hover:bg-ink-50 dark:hover:bg-ink-950/40"
              >
                <Link
                  to={`/workspaces/${wsId}/projects/${project.id}/pipeline-studio/${spec.id}`}
                  className="flex min-w-0 flex-1 items-center gap-3"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-ink-100 text-ink-500 dark:bg-ink-800 dark:text-ink-400">
                    <Workflow className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-ink-900 dark:text-ink-50">
                      {displayExperimentName(spec.name)}
                    </p>
                    <p className="mt-0.5 truncate text-xs text-ink-500 dark:text-ink-400">
                      {t('list.steps', { count: spec.steps.length })}
                    </p>
                  </div>
                </Link>
                <div className="flex shrink-0 items-center gap-2">
                  <Link
                    to={`/workspaces/${wsId}/projects/${project.id}/pipeline-studio`}
                    className="pill-neutral hover:underline"
                    title={t('workspaceList.project')}
                  >
                    {project.name}
                  </Link>
                  <span className="pill-accent text-[10px] uppercase tracking-wide">
                    {t('list.version', { version: spec.version })}
                  </span>
                  <span className="hidden text-xs tabular-nums text-ink-500 dark:text-ink-400 sm:inline">
                    {formatDate(spec.created_at, 'date')}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Pagination page={current} total={rows.length} onPage={setPage} />
    </div>
  );
}
