/** The catalog panel of a dataset page: trust at a glance, deprecation warning, a way into the full catalog entry. */
import { useQuery } from '@tanstack/react-query';
import { TriangleAlert } from 'lucide-react';
import { Link } from 'react-router-dom';
import { catalogApi } from '@/api/catalog';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { CertBadge, FreshnessBadge, ScoreBadge, SensitivityBadge } from './common';
import { docPercent, useC } from './helpers';

export function DatasetCatalogCard({ wsId, dataSourceId }: { wsId: string; dataSourceId: string }) {
  const c = useC();
  const q = useQuery({
    queryKey: ['catalog', 'card', dataSourceId],
    queryFn: () => catalogApi.detail(dataSourceId, { lineage: false, track: true }),
    retry: false,
  });
  const d = q.data;
  if (!d) return null;
  const open = `/workspaces/${wsId}/catalog?asset=${dataSourceId}`;
  const missing = [!d.description ? c('card.noDescription') : null, !d.owner && !d.steward ? c('card.noOwner') : null].filter(Boolean);
  return (
    <Card>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="h-section">{c('card.title')}</h2>
          <HelpTip id="catalog.about" />
          <CertBadge value={d.certification} />
          <SensitivityBadge value={d.sensitivity} />
          <FreshnessBadge value={d.freshness} />
          <ScoreBadge score={d.quality.score} />
          <Link to={open} className="ml-auto text-[12.5px] text-accent-600 hover:underline dark:text-accent-400">
            {c('card.open')}
          </Link>
        </div>
        {d.certification === 'deprecated' ? (
          <p role="alert" className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-2.5 text-[13px] text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            <span>
              {c('card.deprecated')}
              {d.certification_detail.replaced_by ? (
                <>
                  {' '}
                  {c('cert.useInstead')}{' '}
                  <Link to={`/workspaces/${wsId}/datasets/${d.certification_detail.replaced_by.id}`} className="font-medium underline">
                    {d.certification_detail.replaced_by.name}
                  </Link>
                  .
                </>
              ) : null}
              {d.certification_detail.deprecation_note ? ` ${d.certification_detail.deprecation_note}` : ''}
            </span>
          </p>
        ) : null}
        {d.description ? <p className="text-[13px] text-ink-700 dark:text-ink-200">{d.description}</p> : null}
        <dl className="grid gap-x-6 gap-y-1 text-[12.5px] md:grid-cols-2">
          <div className="flex gap-1.5">
            <dt className="text-ink-500">{c('about.owner')}</dt>
            <dd>{d.owner?.name ?? '—'}</dd>
          </div>
          <div className="flex gap-1.5">
            <dt className="text-ink-500">{c('about.steward')}</dt>
            <dd>{d.steward?.name ?? '—'}</dd>
          </div>
          <div className="flex gap-1.5">
            <dt className="text-ink-500">{c('card.documented')}</dt>
            <dd>{c('card.documentedValue', { documented: d.columns_documented, total: d.columns, percent: docPercent(d.columns_documented, d.columns) })}</dd>
          </div>
          <div className="flex gap-1.5">
            <dt className="text-ink-500">{c('about.tags')}</dt>
            <dd>{d.tags.length ? d.tags.join(', ') : '—'}</dd>
          </div>
        </dl>
        {missing.length ? <p className="text-[12.5px] text-ink-500">{c('card.missing', { what: missing.join(', ') })}</p> : null}
      </div>
    </Card>
  );
}
