/**
 * /workspaces/:wsId/transforms: SQL models that read each other, kept as datasets.
 * One page, URL tabs (`?tab=`): models (default), dag, runs, contracts, docs.
 */
import { useParams } from 'react-router-dom';
import { ContractsTab } from '@/components/transforms/ContractsTab';
import { DagTab } from '@/components/transforms/DagTab';
import { DocsTab } from '@/components/transforms/DocsTab';
import { ModelsTab } from '@/components/transforms/ModelsTab';
import { RunsTab } from '@/components/transforms/RunsTab';
import { useT } from '@/components/transforms/common';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useUrlTab } from '@/nav/useUrlTab';

export type TransformsTab = 'models' | 'dag' | 'runs' | 'contracts' | 'docs';

export function Transforms() {
  const tt = useT();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const access = useWorkspaceAccess(wsId);
  const tab = useUrlTab<TransformsTab>({
    tabs: [
      { value: 'models', label: tt('tab.models') },
      { value: 'dag', label: tt('tab.dag') },
      { value: 'runs', label: tt('tab.runs') },
      { value: 'contracts', label: tt('tab.contracts') },
      { value: 'docs', label: tt('tab.docs') },
    ],
    'aria-label': tt('tab.label'),
  });
  return (
    <div className="space-y-5">
      <PageHeader title={tt('page.title')} meta={tt('page.subtitle')} tabs={<Tabs {...tab.tabsProps} />} />
      <div {...tab.panelProps} className="space-y-5">
        {tab.value === 'models' ? <ModelsTab wsId={wsId} canWrite={access.canWrite} /> : null}
        {tab.value === 'dag' ? <DagTab wsId={wsId} /> : null}
        {tab.value === 'runs' ? <RunsTab wsId={wsId} canWrite={access.canWrite} /> : null}
        {tab.value === 'contracts' ? <ContractsTab wsId={wsId} /> : null}
        {tab.value === 'docs' ? <DocsTab wsId={wsId} /> : null}
      </div>
    </div>
  );
}
