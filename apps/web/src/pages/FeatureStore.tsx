/**
 * /workspaces/:wsId/feature-store — the catalogue of reusable features: search,
 * one view's detail (features, freshness, drift, versions, lineage, online try-out),
 * new feature views and point-in-time training sets.
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { Layers, Plus, Table2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { featureStoreApi } from '@/api/endpoints';
import { CreateFeatureViewDialog } from '@/components/featstore/CreateFeatureViewDialog';
import { FeatureViewDetail } from '@/components/featstore/FeatureViewDetail';
import { TrainingSetDialog } from '@/components/featstore/TrainingSetDialog';
import { FreshnessPill } from '@/components/featstore/FreshnessPill';
import type { FeatureView } from '@/components/featstore/featstoreTypes';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { TransformsCard } from '@/components/featstore/FeaturePlatformPanels';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { PageTour } from '@/components/onboarding/PageTour';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

export function FeatureStore() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [query, setQuery] = useState('');
  const [archived, setArchived] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [setOpen, setSetOpen] = useState(false);
  const [built, setBuilt] = useState<string | null>(null);

  const q = query.trim();
  const views = useQuery({
    queryKey: ['feature-views', wsId, q, archived],
    queryFn: () => featureStoreApi.list(wsId, { q: q || undefined, include_archived: archived || undefined }),
    enabled: !!wsId,
  });
  const sets = useQuery({
    queryKey: ['training-sets', wsId],
    queryFn: () => featureStoreApi.trainingSets(wsId),
    enabled: !!wsId,
  });

  const items = views.data ?? [];
  const current = selected ?? items[0]?.id ?? null;
  const nothingYet = views.isSuccess && items.length === 0 && !q && !archived;

  return (
    <div className="space-y-5">
      <PageHeader
        title={
          <span className="inline-flex items-center gap-1.5">
            {t('featureStore.title')} <HelpTip id="data.featureView" />
          </span>
        }
        meta={t('featureStore.meta')}
        primary={
          canWrite ? { label: t('featureStore.newView'), icon: Plus, onClick: () => setCreateOpen(true) } : undefined
        }
        secondary={
          canWrite ? [{ label: t('featureStore.buildSet'), icon: Table2, onClick: () => setSetOpen(true) }] : undefined
        }
      />
      <PageTour id="features" />

      {built ? (
        <p role="status" className="rounded-lg bg-success-50 px-3 py-2 text-sm text-success-700 dark:bg-success-500/15 dark:text-success-400">
          {t('featureStore.set.built', { name: built })}
        </p>
      ) : null}

      {views.isError ? <RetryErrorCard error={views.error} onRetry={() => void views.refetch()} /> : null}

      {nothingYet ? (
        <EmptyState
          icon={Layers}
          title={t('featureStore.emptyTitle')}
          description={t('featureStore.emptyBody')}
          extra={<EmptyNext wsId={wsId} />}
          action={canWrite ? { label: t('featureStore.newView'), icon: Plus, onClick: () => setCreateOpen(true) } : undefined}
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-3">
            <input
              type="search"
              className="input"
              aria-label={t('featureStore.search')}
              placeholder={t('featureStore.search')}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <div className="flex items-center gap-1">
              <label className="flex items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
              <Checkbox checked={archived} onChange={setArchived} aria-label={t('featureStore.showArchived')} />
              {t('featureStore.showArchived')}
            </label>
              <HelpTip id="data.fsShowArchived" />
            </div>
            {views.isSuccess && items.length === 0 ? (
              <p className="text-sm text-ink-500">{t('featureStore.noMatch')}</p>
            ) : null}
            <ul className="space-y-2" aria-label={t('featureStore.title')}>
              {items.map((v) => (
                <li key={v.id}>
                  <ViewRow view={v} active={v.id === current} onSelect={() => setSelected(v.id)} />
                </li>
              ))}
            </ul>
          </div>
          <div className="min-w-0">
            {current ? (
              <FeatureViewDetail key={current} viewId={current} canWrite={canWrite} onDeleted={() => setSelected(null)} />
            ) : views.isSuccess ? (
              <Card>
                <p className="text-sm text-ink-500">{t('featureStore.select')}</p>
              </Card>
            ) : null}
          </div>
        </div>
      )}

      <Card
        header={
          <span className="inline-flex items-center gap-1.5">
            {t('featureStore.trainingSets.title')} <HelpTip id="data.pointInTime" />
          </span>
        }
      >
        {sets.isError ? <RetryErrorCard error={sets.error} onRetry={() => void sets.refetch()} /> : null}
        {sets.data && sets.data.length === 0 ? (
          <p className="text-sm text-ink-500">{t('featureStore.trainingSets.empty')}</p>
        ) : null}
        <ul className="divide-y divide-ink-100 text-[13px] dark:divide-ink-800">
          {(sets.data ?? []).map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 py-2">
              <span className="font-medium">{s.name}</span>
              <span className="text-xs text-ink-500">{t('featureStore.trainingSets.rows', { n: formatInteger(s.row_count) })}</span>
              <span className="text-xs text-ink-500">
                {s.features.map((f) => `${f.name} v${f.version}`).join(', ')}
              </span>
              <span className="text-xs text-ink-500">{s.created_at ? formatDateTime(s.created_at) : ''}</span>
              {s.data_source_id ? (
                <Link
                  className="ml-auto text-xs text-accent-600 hover:underline dark:text-accent-400"
                  to={`/workspaces/${wsId}/datasets/${s.data_source_id}`}
                >
                  {t('featureStore.trainingSets.openData')}
                </Link>
              ) : null}
            </li>
          ))}
        </ul>
      </Card>

      <CreateFeatureViewDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        wsId={wsId}
        onCreated={(v) => {
          setCreateOpen(false);
          setSelected(v.id);
          void qc.invalidateQueries({ queryKey: ['feature-views', wsId] });
        }}
      />
      <TransformsCard workspaceId={wsId} canWrite={canWrite} />
      <TrainingSetDialog
        open={setOpen}
        onClose={() => setSetOpen(false)}
        wsId={wsId}
        onBuilt={(s) => {
          setSetOpen(false);
          setBuilt(s.data_source_name ?? s.name);
        }}
      />
    </div>
  );
}

function ViewRow({ view, active, onSelect }: { view: FeatureView; active: boolean; onSelect: () => void }) {
  const { t } = useTranslation('data');
  return (
    <button
      type="button"
      aria-current={active ? 'true' : undefined}
      onClick={onSelect}
      className={`w-full rounded-xl border px-3 py-2.5 text-left transition-colors ${
        active
          ? 'border-accent-500 bg-accent-50/60 dark:border-accent-500 dark:bg-ink-800'
          : 'border-[#ececef] bg-white hover:bg-ink-50 dark:border-ink-800 dark:bg-ink-900 dark:hover:bg-ink-800'
      }`}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="min-w-0 truncate text-sm font-semibold text-ink-900 dark:text-ink-50">{view.name}</span>
        <span className="text-xs text-ink-500">{t('featureStore.version', { version: view.version })}</span>
        <span className="ml-auto">
          <FreshnessPill freshness={view.freshness} />
        </span>
      </div>
      {view.description ? (
        <p className="mt-0.5 line-clamp-2 text-xs text-ink-600 dark:text-ink-300">{view.description}</p>
      ) : null}
      <p className="mt-1 text-[11px] text-ink-500">
        {t('featureStore.rowMeta', {
          keys: view.entity_keys.join(', '),
          n: formatInteger(view.features.length),
        })}
      </p>
      {view.tags.length || view.drifted_features.length || view.status === 'archived' ? (
        <div className="mt-1 flex flex-wrap gap-1">
          {view.status === 'archived' ? <span className="pill-neutral">{t('featureStore.archived')}</span> : null}
          {view.drifted_features.length ? (
            <span className="pill-warn">{t('featureStore.drifted', { names: view.drifted_features.join(', ') })}</span>
          ) : null}
          {view.tags.map((tag) => (
            <span key={tag} className="pill-neutral">
              {tag}
            </span>
          ))}
        </div>
      ) : null}
    </button>
  );
}
