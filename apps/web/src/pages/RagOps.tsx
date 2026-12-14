/**
 * /workspaces/:wsId/rag: RAG pipelines, gateway guardrails, conversation and agent evaluation, and the
 * prompt playground. One page, four URL tabs (`?tab=`): pipelines (default), guardrails, conversations, playground.
 */
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Database } from 'lucide-react';
import { ragopsApi } from '@/api/ragops';
import { ConversationsTab } from '@/components/ragops/ConversationsTab';
import { GuardrailsTab } from '@/components/ragops/GuardrailsTab';
import { PipelinesTab } from '@/components/ragops/PipelinesTab';
import { PlaygroundTab } from '@/components/ragops/PlaygroundTab';
import { ErrorLine, useT } from '@/components/ragops/common';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { useUrlTab } from '@/nav/useUrlTab';
import { PageTour } from '@/components/onboarding/PageTour';

export type RagOpsTab = 'pipelines' | 'guardrails' | 'conversations' | 'playground';

export function RagOps() {
  const tt = useT();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const tab = useUrlTab<RagOpsTab>({
    tabs: [
      { value: 'pipelines', label: tt('tab.pipelines') },
      { value: 'guardrails', label: tt('tab.guardrails') },
      { value: 'conversations', label: tt('tab.conversations') },
      { value: 'playground', label: tt('tab.playground') },
    ],
    'aria-label': tt('tab.label'),
  });
  const summary = useQuery({ queryKey: ['ragops', wsId, 'summary'], queryFn: () => ragopsApi.summary(wsId), enabled: !!wsId });
  const s = summary.data;

  return (
    <div className="space-y-5">
      <PageHeader title={tt('page.title')} meta={tt('page.subtitle')} tabs={<Tabs {...tab.tabsProps} />} />
      <PageTour id="rag" />
      <div {...tab.panelProps} className="space-y-5">
        {summary.isError ? <ErrorLine error={summary.error} /> : null}
        {summary.isLoading ? <p className="text-[13px] text-ink-500">{tt('common.loading')}</p> : null}
        {summary.isError ? <EmptyState icon={Database} title={tt('page.unavailableTitle')} description={tt('page.unavailableBody')} /> : null}
        {s && tab.value === 'pipelines' ? <PipelinesTab wsId={wsId} summary={s} /> : null}
        {s && tab.value === 'guardrails' ? <GuardrailsTab wsId={wsId} summary={s} /> : null}
        {s && tab.value === 'conversations' ? <ConversationsTab wsId={wsId} summary={s} /> : null}
        {s && tab.value === 'playground' ? <PlaygroundTab wsId={wsId} canWrite={s.can_write} /> : null}
      </div>
    </div>
  );
}
