/** Data engineer home: sources, workflows (failing first), schedules and the data tools. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CalendarClock, Database, GitBranch, Layers, ShieldCheck, Shapes, Wand2 } from 'lucide-react';
import { dataSourcesApi, orchestrationApi, schedulesApi } from '@/api/endpoints';
import { formatRelativeTime } from '@/i18n/format';
import { HOME_QUERY, HomeList, HomeSection, QuickActions, StatTile, TileGrid } from '@/pages/home/HomeWidgets';

export function DeHome({ wsId }: { wsId: string }) {
  const { t } = useTranslation('home');
  const w = `/workspaces/${wsId}`;
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId), ...HOME_QUERY });
  const workflows = useQuery({
    queryKey: ['home', wsId, 'workflows'],
    queryFn: () => orchestrationApi.list(wsId, { limit: 100 }),
    ...HOME_QUERY,
  });
  const schedules = useQuery({ queryKey: ['schedules', wsId], queryFn: () => schedulesApi.list(wsId), ...HOME_QUERY });
  const wf = workflows.data?.items ?? [];
  const failing = wf.filter((p) => p.last_run_status === 'failed');
  const byStatus = [...failing, ...wf.filter((p) => p.last_run_status !== 'failed')].slice(0, 6);
  const newest = [...(sources.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5);

  return (
    <>
      <HomeSection title={t('de.title')}>
        <TileGrid>
          <StatTile label={t('de.sources')} value={sources.data?.length} loading={sources.isLoading} to={`${w}/datasets`} icon={Database} />
          <StatTile label={t('de.workflows')} value={workflows.data ? wf.length : undefined} loading={workflows.isLoading} to={`${w}/orchestration`} icon={GitBranch} />
          <StatTile label={t('de.failing')} value={workflows.data ? failing.length : undefined} loading={workflows.isLoading} to={`${w}/orchestration`} tone="warn" />
          <StatTile label={t('de.schedules')} value={schedules.data?.items.length} loading={schedules.isLoading} to={`${w}/schedules`} icon={CalendarClock} />
        </TileGrid>
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t('de.workflowList')}</h3>
            <HomeList
              empty={t('de.noWorkflows')}
              rows={byStatus.map((p) => ({
                key: p.id,
                label: p.name,
                to: `${w}/orchestration/${p.id}`,
                icon: GitBranch,
                meta: t(`statusLabels.${p.last_run_status ?? 'never'}` as 'statusLabels.never'),
                bad: p.last_run_status === 'failed',
              }))}
            />
          </div>
          <div>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t('de.recentSources')}</h3>
            <HomeList
              empty={t('de.noSources')}
              rows={newest.map((s) => ({
                key: s.id,
                label: s.name,
                to: `${w}/datasets/${s.id}`,
                icon: Database,
                meta: formatRelativeTime(s.created_at),
              }))}
            />
          </div>
        </div>
      </HomeSection>
      <QuickActions
        actions={[
          { key: 'add', label: t('de.addData'), to: `${w}/datasets`, icon: Database },
          { key: 'prepare', label: t('de.prepare'), to: `${w}/prepare`, icon: Wand2 },
          { key: 'workflow', label: t('de.newWorkflow'), to: `${w}/orchestration`, icon: GitBranch },
          { key: 'transforms', label: t('de.transforms'), to: `${w}/transforms`, icon: Shapes, soon: true },
          { key: 'features', label: t('de.featureStore'), to: `${w}/feature-store`, icon: Layers },
          { key: 'quality', label: t('de.quality'), to: `${w}/datasets`, icon: ShieldCheck },
        ]}
      />
    </>
  );
}
