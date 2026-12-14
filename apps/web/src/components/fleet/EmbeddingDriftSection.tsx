/** Health tab section: pick an endpoint and see its text and embedding drift. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { deploymentsApi } from '@/api/endpoints';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { Select } from '@/components/ui/Select';
import { EmbeddingDriftCard } from './EmbeddingDriftCard';
import { HINT } from './fleetUi';

export function EmbeddingDriftSection({ wsId }: { wsId: string }) {
  const { t } = useTranslation('deploy');
  const list = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
  });
  const [picked, setPicked] = useState('');
  const items = (list.data ?? []).filter((d) => d.status !== 'archived');
  const id = picked || items[0]?.id || '';
  return (
    <section className="space-y-3" aria-label={t('fleet.embedding.sectionTitle')}>
      <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('fleet.embedding.sectionTitle')}</h3>
      <p className={HINT}>{t('fleet.embedding.sectionBody')}</p>
      {items.length === 0 ? (
        <p className={HINT}>{t('fleet.embedding.noEndpoints')}</p>
      ) : (
        <>
          <div className="max-w-xs space-y-1">
            <HelpLabel htmlFor="emb-endpoint" help="deploy.embeddingDrift">
              {t('fleet.embedding.endpoint')}
            </HelpLabel>
            <Select
              id="emb-endpoint"
              value={id}
              onChange={setPicked}
              options={items.map((d) => ({ value: d.id, label: d.endpoint_slug }))}
            />
          </div>
          {id && <EmbeddingDriftCard deploymentId={id} />}
        </>
      )}
    </section>
  );
}
