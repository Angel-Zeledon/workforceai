/** ML engineer home: endpoints (problems first), approvals, models and the operate tools. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CheckCircle2, Coins, FlaskConical, GitBranch, HeartPulse, Package, Rocket } from 'lucide-react';
import { deploymentsApi, governanceApi, registryApi } from '@/api/endpoints';
import { formatRelativeTime } from '@/i18n/format';
import { HOME_QUERY, HomeList, HomeSection, QuickActions, StatTile, TileGrid } from '@/pages/home/HomeWidgets';

export function MleHome({ wsId }: { wsId: string }) {
  const { t } = useTranslation('home');
  const w = `/workspaces/${wsId}`;
  const endpoints = useQuery({ queryKey: ['deployments', wsId], queryFn: () => deploymentsApi.list(wsId), ...HOME_QUERY });
  const approvals = useQuery({
    queryKey: ['approvals', wsId, 'pending'],
    queryFn: () => governanceApi.list(wsId, 'pending'),
    ...HOME_QUERY,
  });
  const models = useQuery({ queryKey: ['registered-models', wsId], queryFn: () => registryApi.list(wsId), ...HOME_QUERY });
  const all = endpoints.data ?? [];
  const problem = (s: string) => s === 'paused' || s === 'pending_approval' || s === 'rejected';
  const sorted = [...all.filter((d) => problem(d.status)), ...all.filter((d) => !problem(d.status))].slice(0, 6);

  return (
    <>
      <HomeSection title={t('mle.title')}>
        <TileGrid>
          <StatTile
            label={t('mle.active')}
            value={endpoints.data ? all.filter((d) => d.status === 'active').length : undefined}
            loading={endpoints.isLoading}
            to={`${w}/deployments`}
            icon={Rocket}
          />
          <StatTile
            label={t('mle.attention')}
            value={endpoints.data ? all.filter((d) => problem(d.status)).length : undefined}
            loading={endpoints.isLoading}
            to={`${w}/deployments`}
            tone="warn"
          />
          <StatTile
            label={t('mle.approvals')}
            value={approvals.data?.length}
            loading={approvals.isLoading}
            to={`${w}/models?tab=approvals`}
            tone="warn"
            icon={CheckCircle2}
          />
          <StatTile label={t('mle.models')} value={models.data?.length} loading={models.isLoading} to={`${w}/models`} icon={Package} />
        </TileGrid>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t('mle.endpointList')}</h3>
        <HomeList
          empty={t('mle.noEndpoints')}
          rows={sorted.map((d) => ({
            key: d.id,
            label: d.endpoint_slug,
            to: `/deployments/${d.id}`,
            icon: Rocket,
            meta: `${t(`statusLabels.${d.status}` as 'statusLabels.active')} · ${
              d.last_inference_at ? t('mle.lastCall', { when: formatRelativeTime(d.last_inference_at) }) : t('mle.neverCalled')
            }`,
            bad: problem(d.status),
          }))}
        />
      </HomeSection>
      <QuickActions
        actions={[
          { key: 'review', label: t('mle.review'), to: `${w}/models?tab=approvals`, icon: CheckCircle2 },
          { key: 'health', label: t('mle.health'), to: `${w}/deployments?tab=health`, icon: HeartPulse },
          { key: 'costs', label: t('mle.costs'), to: `${w}/costs`, icon: Coins },
          { key: 'workflows', label: t('mle.workflows'), to: `${w}/orchestration`, icon: GitBranch },
          { key: 'packages', label: t('mle.packages'), to: `${w}/model-packages`, icon: FlaskConical },
        ]}
      />
    </>
  );
}
