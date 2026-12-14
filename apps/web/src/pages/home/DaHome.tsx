/** Data analyst home: governed metrics, reports, datasets and the analysis tools. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Compass, Database, FileBarChart, LayoutDashboard, Lightbulb, Sigma, TerminalSquare, Users } from 'lucide-react';
import { dataSourcesApi } from '@/api/endpoints';
import { metricsApi } from '@/api/metrics';
import { trackingReportsApi } from '@/api/trackingReports';
import { HOME_QUERY, HomeList, HomeSection, QuickActions, StatTile, TileGrid } from '@/pages/home/HomeWidgets';

export function DaHome({ wsId }: { wsId: string }) {
  const { t } = useTranslation('home');
  const w = `/workspaces/${wsId}`;
  const metrics = useQuery({ queryKey: ['home', wsId, 'metrics'], queryFn: () => metricsApi.list(wsId), ...HOME_QUERY });
  const reports = useQuery({
    queryKey: ['home', wsId, 'reports'],
    queryFn: () => trackingReportsApi.listReports(wsId),
    ...HOME_QUERY,
  });
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId), ...HOME_QUERY });
  const items = metrics.data?.items ?? [];

  return (
    <>
      <HomeSection title={t('da.title')}>
        <TileGrid>
          <StatTile label={t('da.metrics')} value={metrics.data ? items.length : undefined} loading={metrics.isLoading} to={`${w}/metrics`} icon={Sigma} />
          <StatTile
            label={t('da.approvedMetrics')}
            value={metrics.data ? items.filter((m) => m.status === 'approved').length : undefined}
            loading={metrics.isLoading}
            to={`${w}/metrics`}
          />
          <StatTile label={t('da.reports')} value={reports.data?.length} loading={reports.isLoading} to={`${w}/reports`} icon={FileBarChart} />
          <StatTile label={t('da.datasets')} value={sources.data?.length} loading={sources.isLoading} to={`${w}/datasets`} icon={Database} />
        </TileGrid>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t('da.metricList')}</h3>
        <HomeList
          empty={t('da.noMetrics')}
          rows={items.slice(0, 6).map((m) => ({
            key: m.id,
            label: m.name,
            to: `${w}/metrics`,
            icon: Sigma,
            meta: m.status === 'approved' ? `v${m.approved_version ?? m.latest_version ?? ''}` : t('statusLabels.waiting'),
          }))}
        />
      </HomeSection>
      <QuickActions
        actions={[
          { key: 'ask', label: t('da.ask'), to: `${w}/start`, icon: Lightbulb },
          { key: 'sql', label: t('da.sql'), to: `${w}/queries`, icon: TerminalSquare, soon: true },
          { key: 'explore', label: t('da.explore'), to: `${w}/explore`, icon: Compass, soon: true },
          { key: 'dashboards', label: t('da.dashboards'), to: `${w}/dashboards`, icon: LayoutDashboard, soon: true },
          { key: 'customers', label: t('da.customers'), to: `${w}/customers`, icon: Users },
          { key: 'reports', label: t('da.newReport'), to: `${w}/reports`, icon: FileBarChart },
        ]}
      />
    </>
  );
}
