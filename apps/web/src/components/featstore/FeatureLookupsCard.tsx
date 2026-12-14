/**
 * Deployment overview card: features the endpoint reads from the online store,
 * so callers send only the entity key (REST, batch files and scheduled predictions).
 */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Plus, X } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { featureStoreApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import type { FeatureLookupInput } from './featstoreTypes';
import { FreshnessPill } from './FreshnessPill';

interface Draft extends FeatureLookupInput {
  key_map: Record<string, string>;
}

export function FeatureLookupsCard({
  deploymentId,
  workspaceId,
  canWrite,
}: {
  deploymentId: string;
  workspaceId: string;
  canWrite: boolean;
}) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const lookups = useQuery({
    queryKey: ['feature-lookups', deploymentId],
    queryFn: () => featureStoreApi.lookups(deploymentId),
  });
  const views = useQuery({
    queryKey: ['feature-views', workspaceId, ''],
    queryFn: () => featureStoreApi.list(workspaceId),
    enabled: canWrite && !!workspaceId,
  });
  const [draft, setDraft] = useState<Draft[] | null>(null);
  const [adding, setAdding] = useState('');

  useEffect(() => {
    if (lookups.data && draft === null) {
      setDraft(
        lookups.data.map((l) => ({ feature_view_id: l.feature_view_id, features: l.features, key_map: { ...l.key_map } })),
      );
    }
  }, [lookups.data, draft]);

  const save = useMutation({
    mutationFn: (items: Draft[]) =>
      featureStoreApi.setLookups(
        deploymentId,
        items.map((d) => ({
          feature_view_id: d.feature_view_id,
          features: d.features && d.features.length ? d.features : undefined,
          key_map: Object.fromEntries(Object.entries(d.key_map).filter(([k, v]) => v && v !== k)),
        })),
      ),
    onSuccess: (items) => {
      qc.setQueryData(['feature-lookups', deploymentId], items);
      setDraft(null);
    },
  });

  if (lookups.isError) return <RetryErrorCard error={lookups.error} onRetry={() => void lookups.refetch()} />;
  // Nothing to show a reader of a deployment without lookups.
  if (!canWrite && (lookups.data ?? []).length === 0) return null;
  const byId = new Map((views.data ?? []).map((v) => [v.id, v]));
  const saved = lookups.data ?? [];
  const items = draft ?? [];
  const dirty = JSON.stringify(items) !== JSON.stringify(saved.map((l) => ({ feature_view_id: l.feature_view_id, features: l.features, key_map: l.key_map })));
  const free = (views.data ?? []).filter((v) => !items.some((d) => d.feature_view_id === v.id));

  return (
    <Card
      header={
        <>
          <WithHelp id="data.featureLookup">{t('featureStore.lookups.title')}</WithHelp>
          <Link className="ml-auto text-xs font-normal text-accent-600 hover:underline dark:text-accent-400" to={`/workspaces/${workspaceId}/feature-store`}>
            {t('featureStore.lookups.openStore')}
          </Link>
        </>
      }
    >
      <div className="space-y-3 text-[13px]">
        <p className="text-xs text-ink-500">{t('featureStore.lookups.body')}</p>
        {items.length === 0 ? <p className="text-xs text-ink-500">{t('featureStore.lookups.empty')}</p> : null}
        <ul className="space-y-3">
          {items.map((d, i) => {
            const savedRow = saved.find((l) => l.feature_view_id === d.feature_view_id);
            const view = byId.get(d.feature_view_id);
            const name = view?.name ?? savedRow?.feature_view ?? d.feature_view_id;
            const keys = view?.entity_keys ?? savedRow?.entity_keys ?? [];
            const features = d.features?.length ? d.features : (view?.features.map((f) => f.name) ?? savedRow?.features ?? []);
            return (
              <li key={d.feature_view_id} className="rounded-lg border border-ink-200 p-2.5 dark:border-ink-700">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{name}</span>
                  {savedRow?.freshness ? <FreshnessPill freshness={savedRow.freshness} /> : null}
                  {canWrite ? (
                    <Button
                      variant="ghost"
                      className="ml-auto"
                      icon={X}
                      aria-label={t('featureStore.lookups.remove', { name })}
                      onClick={() => setDraft(items.filter((_, j) => j !== i))}
                    />
                  ) : null}
                </div>
                <p className="mt-1 text-xs text-ink-500">{t('featureStore.lookups.features', { names: features.join(', ') })}</p>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {keys.map((k) => (
                    <div key={k}>
                      <div className="flex items-center gap-1">
                        <label className="field" htmlFor={`lk-${d.feature_view_id}-${k}`}>
                        {t('featureStore.lookups.field', { key: k })}
                      </label>
                        <HelpTip id="data.featureLookup" />
                      </div>
                      <input
                        id={`lk-${d.feature_view_id}-${k}`}
                        className="input"
                        disabled={!canWrite}
                        value={d.key_map[k] ?? k}
                        onChange={(e) =>
                          setDraft(
                            items.map((x, j) => (j === i ? { ...x, key_map: { ...x.key_map, [k]: e.target.value } } : x)),
                          )
                        }
                      />
                    </div>
                  ))}
                </div>
              </li>
            );
          })}
        </ul>
        {canWrite ? (
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-[12rem] flex-1">
              <div className="flex items-center gap-1">
                <label className="field" htmlFor={`lk-add-${deploymentId}`}>
                {t('featureStore.lookups.view')}
              </label>
                <HelpTip id="data.featureView" />
              </div>
              <Select
                id={`lk-add-${deploymentId}`}
                value={adding}
                onChange={setAdding}
                options={[
                  { value: '', label: t('featureStore.lookups.pick') },
                  ...free.filter((v) => v.online_enabled).map((v) => ({ value: v.id, label: `${v.name} v${v.version}` })),
                ]}
              />
            </div>
            <Button
              icon={Plus}
              disabled={!adding}
              onClick={() => {
                setDraft([...items, { feature_view_id: adding, key_map: {} }]);
                setAdding('');
              }}
            >
              {t('featureStore.lookups.add')}
            </Button>
            <Button variant="primary" disabled={!dirty || save.isPending} onClick={() => save.mutate(items)}>
              {save.isPending ? t('featureStore.lookups.saving') : t('featureStore.lookups.save')}
            </Button>
          </div>
        ) : null}
        {save.isError ? <p className="error">{errorMessage(save.error)}</p> : null}
      </div>
    </Card>
  );
}
