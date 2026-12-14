/**
 * /workspaces/:wsId/runs — runs across every project of the workspace, with a
 * project column and filter. The sidebar lands here when no project can be
 * picked for the user (none in the URL, none remembered, several to choose
 * from); `GET /workspaces/{id}/runs` only returns projects the caller can read.
 */

import { WithHelp } from '@/components/ui/HelpTip';
import { useEffect, useState } from 'react';
import { DownloadCloud } from 'lucide-react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { projectsApi, runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';
import { WandbImportDialog } from '@/components/integrations/WandbImportDialog';
import { Pagination } from '@/components/ui/Pagination';
import { DEFAULT_PAGE_SIZE } from '@/components/ui/paginate';
import { RunCard, RunRow } from '@/pages/ProjectRuns';
import { useIsDesktop } from '@/hooks/useMediaQuery';
import { openInPipelineHref } from '@/nav/runLinks';
import { useUrlState } from '@/nav/useUrlState';

const STATUSES = ['queued', 'running', 'succeeded', 'failed', 'cancelled'] as const;
const SEARCH_DEBOUNCE_MS = 300;

export function WorkspaceRuns() {
  const { t } = useTranslation('runs');
  const desktop = useIsDesktop();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { params, patch, page, setPage } = useUrlState();
  const statusParam = params.get('status') ?? '';
  const status = (STATUSES as readonly string[]).includes(statusParam) ? statusParam : '';
  const projectId = params.get('project') ?? '';
  const q = params.get('q') ?? '';
  const [search, setSearch] = useState(q);
  const [wandbOpen, setWandbOpen] = useState(false);

  useEffect(() => {
    const id = setTimeout(() => {
      const next = search.trim();
      if (next !== q) patch({ q: next, page: null });
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(id);
    // Only typing asks; `q` moving on its own (Back) must not be undone.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: !!wsId,
    staleTime: 30_000,
  });
  const list = useQuery({
    queryKey: ['workspace-runs', wsId, projectId, status, q, page],
    queryFn: () =>
      runsApi.listForWorkspace(wsId, {
        limit: DEFAULT_PAGE_SIZE,
        offset: page * DEFAULT_PAGE_SIZE,
        status: status || undefined,
        q: q || undefined,
        project_id: projectId || undefined,
      }),
    enabled: !!wsId,
    placeholderData: keepPreviousData,
  });
  const items = list.data?.items ?? [];
  const pristine = !status && !q && !projectId;

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('workspaceRuns.title')}
        meta={t('workspaceRuns.subtitle')}
        secondary={[
          { label: t('workspaceRuns.importWandb'), icon: DownloadCloud, onClick: () => setWandbOpen(true) },
        ]}
      />
      <WandbImportDialog
        workspaceId={wsId}
        open={wandbOpen}
        onClose={() => setWandbOpen(false)}
        projectId={projectId || undefined}
      />

      <div className="flex flex-wrap items-end gap-3">
        <label className="field">
          <span className="muted small">{t('workspaceRuns.project')}</span>
          <select
            className="input"
            value={projectId}
            onChange={(e) => patch({ project: e.target.value, page: null })}
          >
            <option value="">{t('workspaceRuns.allProjects')}</option>
            {(projects.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="muted small">{t('projectRuns.filters.status')}</span>
          <select
            className="input"
            value={status}
            onChange={(e) => patch({ status: e.target.value, page: null })}
          >
            <option value="">{t('projectRuns.filters.allStatuses')}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`runStatus.${s}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="muted small">{t('projectRuns.filters.search')}</span>
          <input
            className="input"
            type="search"
            value={search}
            placeholder={t('projectRuns.filters.searchPlaceholder')}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      </div>

      {list.isLoading && <div className="card text-sm text-ink-500">{t('projectRuns.loading')}</div>}
      {list.isError && (
        <div role="alert" className="card flex flex-wrap items-center justify-between gap-3 text-sm text-danger-600 dark:text-danger-400">
          <span>
            {t('projectRuns.error')} {errorMessage(list.error)}
          </span>
          <Button onClick={() => void list.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
        </div>
      )}
      {list.data && items.length === 0 && pristine && (
        <div className="rounded-xl border border-dashed border-ink-300 p-10 text-center dark:border-ink-700">
          <h2 className="text-base font-semibold">{t('workspaceRuns.emptyTitle')}</h2>
          <p className="mt-1 text-sm text-ink-500">{t('workspaceRuns.emptyBody')}</p>
          <Link className="btn-primary mt-5 inline-flex" to={`/workspaces/${wsId}/projects`}>
            {t('workspaceRuns.emptyCta')}
          </Link>
        </div>
      )}
      {list.data && items.length === 0 && !pristine && (
        <p className="text-sm text-ink-500">{t('projectRuns.noMatch')}</p>
      )}
      {items.length > 0 && !desktop && (
        <ul className="space-y-2.5" aria-label={t('projectRuns.columns.run')}>
          {items.map((r) => (
            <RunCard
              key={r.id}
              run={r}
              projectHref={`/workspaces/${wsId}/projects/${r.project_id}/runs`}
              pipelineHref={openInPipelineHref({ ...r, workspace_id: wsId, project_id: r.project_id ?? '' })}
            />
          ))}
        </ul>
      )}
      {items.length > 0 && desktop && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-ink-200 bg-white text-ink-500 dark:border-ink-800 dark:bg-ink-900">
                <tr>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="runs.runColumns">{t('projectRuns.columns.run')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="workspace.project">{t('workspaceRuns.project')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="runs.trialStatus">{t('projectRuns.columns.status')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="runs.bestModel">{t('projectRuns.columns.bestModel')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="analysis.runMetric">{t('projectRuns.columns.metric')}</WithHelp></th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <RunRow
                    key={r.id}
                    run={r}
                    projectHref={`/workspaces/${wsId}/projects/${r.project_id}/runs`}
                    pipelineHref={openInPipelineHref({ ...r, workspace_id: wsId, project_id: r.project_id ?? '' })}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <Pagination page={page} total={list.data?.total ?? 0} onPage={setPage} />
    </div>
  );
}
