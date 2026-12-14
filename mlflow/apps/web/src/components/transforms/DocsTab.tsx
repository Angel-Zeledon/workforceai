/** Generated reference of every model: description, columns, tests, what it reads and what reads it. */
import { useQuery } from '@tanstack/react-query';
import { BookOpen } from 'lucide-react';
import { transformsApi } from '@/api/transforms';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { ErrorLine, useT } from './common';
import { FreshnessPill } from './FreshnessPill';

export function DocsTab({ wsId }: { wsId: string }) {
  const tt = useT();
  const q = useQuery({ queryKey: ['transforms', wsId, 'docs'], queryFn: () => transformsApi.docs(wsId) });
  const items = q.data ?? [];
  if (q.isSuccess && items.length === 0) return <EmptyState icon={BookOpen} title={tt('docs.emptyTitle')} description={tt('docs.emptyBody')} />;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('docs.intro')}</p>
          <HelpTip id="transforms.docs" />
        </div>
        <a className="text-[13px] text-accent-700 underline dark:text-accent-300" href={`/api/v1/workspaces/${wsId}/transforms/docs?format=markdown`} target="_blank" rel="noreferrer">
          {tt('docs.markdown')}
        </a>
      </div>
      <ErrorLine error={q.error} />
      {items.map((d) => (
        <article key={d.id} className="space-y-2 rounded-lg border border-ink-200 p-4 dark:border-ink-700">
          <header className="flex flex-wrap items-center gap-2">
            <h3 className="text-[14.5px] font-semibold">{d.name}</h3>
            <span className="pill-neutral">{tt(`mat.${d.materialize}`)}</span>
            <FreshnessPill value={d.freshness} />
            {!d.documented ? <span className="pill-warn">{tt('docs.undocumented')}</span> : null}
          </header>
          <p className="text-[13px] text-ink-700 dark:text-ink-200">{d.description || tt('docs.noDescription')}</p>
          <p className="text-[12px] text-ink-500">
            {tt('docs.reads')}: {[...(d.reads.models ?? []), ...(d.reads.data ?? []), ...(d.reads.tables ?? [])].join(', ') || '—'} · {tt('docs.readBy')}: {d.read_by.join(', ') || '—'}
          </p>
          {d.columns.length ? (
            <table className="w-full text-left text-[12.5px]">
              <thead className="text-ink-500">
                <tr>
                  <th className="py-1 pr-3">{tt('docs.column')}</th>
                  <th className="py-1 pr-3">{tt('docs.type')}</th>
                  <th className="py-1">{tt('docs.description')}</th>
                </tr>
              </thead>
              <tbody>
                {d.columns.map((c) => (
                  <tr key={c.name} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="py-1 pr-3 font-mono">{c.name}</td>
                    <td className="py-1 pr-3 text-ink-500">{c.dtype ?? ''}</td>
                    <td className="py-1">{c.description ?? <span className="text-ink-400">—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
          {d.tests.length ? <p className="text-[12px] text-ink-500">{tt('docs.tests')}: {d.tests.map((t) => String(t.id ?? t.type)).join(', ')}</p> : null}
        </article>
      ))}
    </div>
  );
}
