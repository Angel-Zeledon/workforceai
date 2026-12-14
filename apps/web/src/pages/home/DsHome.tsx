/** Data scientist home: running and recent runs, registered models, projects and the build tools. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FolderKanban, LayoutTemplate, Lightbulb, NotebookPen, Package, Play, Plus, SlidersHorizontal } from 'lucide-react';
import { projectsApi, registryApi, runsApi } from '@/api/endpoints';
import { formatRelativeTime } from '@/i18n/format';
import { HOME_QUERY, HomeList, HomeSection, QuickActions, StatTile, TileGrid } from '@/pages/home/HomeWidgets';

export function DsHome({ wsId }: { wsId: string }) {
  const { t } = useTranslation('home');
  const w = `/workspaces/${wsId}`;
  const recent = useQuery({
    queryKey: ['home', wsId, 'runs', 'recent'],
    queryFn: () => runsApi.listForWorkspace(wsId, { limit: 6 }),
    ...HOME_QUERY,
  });
  const running = useQuery({
    queryKey: ['home', wsId, 'runs', 'running'],
    queryFn: () => runsApi.listForWorkspace(wsId, { status: 'running', limit: 1 }),
    ...HOME_QUERY,
  });
  const models = useQuery({ queryKey: ['registered-models', wsId], queryFn: () => registryApi.list(wsId), ...HOME_QUERY });
  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId), ...HOME_QUERY });

  return (
    <>
      <HomeSection title={t('ds.title')}>
        <TileGrid>
          <StatTile label={t('ds.running')} value={running.data?.total} loading={running.isLoading} to={`${w}/runs?status=running`} icon={Play} />
          <StatTile label={t('ds.recentRuns')} value={recent.data?.total} loading={recent.isLoading} to={`${w}/runs`} />
          <StatTile label={t('ds.models')} value={models.data?.length} loading={models.isLoading} to={`${w}/models`} icon={Package} />
          <StatTile label={t('ds.projects')} value={projects.data?.length} loading={projects.isLoading} to={`${w}/projects`} icon={FolderKanban} />
        </TileGrid>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t('ds.runList')}</h3>
        <HomeList
          empty={t('ds.noRuns')}
          rows={(recent.data?.items ?? []).map((r) => ({
            key: r.id,
            label: r.tracking_name || r.pipeline_name || r.experiment_name || r.id.slice(0, 6),
            to: `/runs/${r.id}`,
            icon: Play,
            meta: `${t(`statusLabels.${r.status}` as 'statusLabels.never')} · ${formatRelativeTime(r.started_at ?? r.created_at)}`,
            bad: r.status === 'failed',
          }))}
        />
      </HomeSection>
      <QuickActions
        actions={[
          { key: 'project', label: t('ds.newProject'), to: `${w}/projects?new=project`, icon: Plus },
          { key: 'notebooks', label: t('ds.notebooks'), to: `${w}/notebook-servers`, icon: NotebookPen },
          { key: 'runs', label: t('ds.runs'), to: `${w}/runs`, icon: Play },
          { key: 'useCases', label: t('ds.useCases'), to: `${w}/use-cases`, icon: Lightbulb },
          { key: 'templates', label: t('ds.templates'), to: `${w}/templates`, icon: LayoutTemplate },
          { key: 'optimization', label: t('ds.optimization'), to: `${w}/runs`, icon: SlidersHorizontal },
        ]}
      />
    </>
  );
}
