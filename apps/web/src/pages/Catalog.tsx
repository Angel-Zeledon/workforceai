/**
 * /workspaces/:wsId/catalog: find trusted data. Datasets (search by name, column, tag or glossary term,
 * facets, the page of one dataset) and the business glossary. `?asset=` opens a dataset, `?tab=glossary`.
 */
import { useParams, useSearchParams } from 'react-router-dom';
import { AssetPanel } from '@/components/catalog/AssetPanel';
import { CatalogList } from '@/components/catalog/CatalogList';
import { GlossaryTab } from '@/components/catalog/GlossaryTab';
import { useC } from '@/components/catalog/helpers';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useUrlTab } from '@/nav/useUrlTab';

export type CatalogTab = 'datasets' | 'glossary';

export function Catalog() {
  const c = useC();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const access = useWorkspaceAccess(wsId);
  const [params, setParams] = useSearchParams();
  const asset = params.get('asset');
  const tab = useUrlTab<CatalogTab>({
    tabs: [
      { value: 'datasets', label: c('tab.datasets') },
      { value: 'glossary', label: c('tab.glossary') },
    ],
    'aria-label': c('tab.label'),
  });
  const select = (id: string | null) => {
    const p = new URLSearchParams(params);
    if (id) p.set('asset', id);
    else p.delete('asset');
    p.delete('column');
    setParams(p, { replace: true });
  };
  return (
    <div className="space-y-5">
      <PageHeader title={c('page.title')} meta={c('page.subtitle')} tabs={<Tabs {...tab.tabsProps} />} />
      <div {...tab.panelProps} className="space-y-5">
        {tab.value === 'datasets' ? (
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
            <CatalogList wsId={wsId} selected={asset} onSelect={select} />
            {asset ? (
              <AssetPanel key={asset} wsId={wsId} dataSourceId={asset} canWrite={access.canWrite} track />
            ) : (
              <p className="text-[13px] text-ink-500">{c('page.pick')}</p>
            )}
          </div>
        ) : null}
        {tab.value === 'glossary' ? <GlossaryTab wsId={wsId} canWrite={access.canWrite} /> : null}
      </div>
    </div>
  );
}
