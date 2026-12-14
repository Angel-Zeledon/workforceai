/** AI / agent engineer home: gateway endpoints, prompts, RAG pipelines and the AI tools. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Bot, Boxes, Brain, ListChecks, ScrollText, Server, Zap } from 'lucide-react';
import { genaiApi } from '@/api/genai';
import { llmApi } from '@/api/llmEndpoints';
import { ragopsApi } from '@/api/ragops';
import { HOME_QUERY, HomeList, HomeSection, QuickActions, StatTile, TileGrid } from '@/pages/home/HomeWidgets';

export function AeHome({ wsId }: { wsId: string }) {
  const { t } = useTranslation('home');
  const w = `/workspaces/${wsId}`;
  const endpoints = useQuery({ queryKey: ['home', wsId, 'llm-endpoints'], queryFn: () => llmApi.endpoints(wsId), ...HOME_QUERY });
  const providers = useQuery({ queryKey: ['home', wsId, 'llm-providers'], queryFn: () => llmApi.providers(wsId), ...HOME_QUERY });
  const prompts = useQuery({ queryKey: ['home', wsId, 'prompts'], queryFn: () => genaiApi.prompts(wsId), ...HOME_QUERY });
  const rag = useQuery({ queryKey: ['home', wsId, 'rag'], queryFn: () => ragopsApi.pipelines(wsId), ...HOME_QUERY });

  return (
    <>
      <HomeSection title={t('ae.title')}>
        <TileGrid>
          <StatTile label={t('ae.gateways')} value={endpoints.data?.length} loading={endpoints.isLoading} to={`${w}/llm-endpoints`} icon={Zap} />
          <StatTile label={t('ae.providers')} value={providers.data?.length} loading={providers.isLoading} to={`${w}/llm-endpoints`} icon={Server} />
          <StatTile label={t('ae.prompts')} value={prompts.data?.length} loading={prompts.isLoading} to={`${w}/prompts`} icon={ScrollText} />
          <StatTile label={t('ae.rag')} value={rag.data?.length} loading={rag.isLoading} to={`${w}/rag`} icon={Boxes} />
        </TileGrid>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t('ae.endpointList')}</h3>
        <HomeList
          empty={t('ae.noEndpoints')}
          rows={(endpoints.data ?? []).slice(0, 6).map((e) => ({
            key: e.id,
            label: e.name,
            to: `${w}/llm-endpoints`,
            icon: Zap,
            meta: e.primary_model,
          }))}
        />
      </HomeSection>
      <QuickActions
        actions={[
          { key: 'gateway', label: t('ae.gateway'), to: `${w}/llm-endpoints`, icon: Zap },
          { key: 'prompts', label: t('ae.promptsAction'), to: `${w}/prompts`, icon: ScrollText },
          { key: 'traces', label: t('ae.traces'), to: `${w}/traces`, icon: ListChecks },
          { key: 'rag', label: t('ae.ragAction'), to: `${w}/rag`, icon: Boxes },
          { key: 'agents', label: t('ae.agents'), to: `${w}/agents`, icon: Bot, soon: true },
          { key: 'finetune', label: t('ae.finetune'), to: `${w}/finetune`, icon: Brain },
        ]}
      />
    </>
  );
}
