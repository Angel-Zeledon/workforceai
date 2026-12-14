/** Every dataset with its freshness against its limit and the status of its data contract. */
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { ShieldCheck } from 'lucide-react';
import { contractsApi } from '@/api/transforms';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';
import { ErrorLine, statusPill, useT } from './common';
import { FreshnessPill } from './FreshnessPill';

export function ContractsTab({ wsId }: { wsId: string }) {
  const tt = useT();
  const q = useQuery({ queryKey: ['freshness', wsId], queryFn: () => contractsApi.freshness(wsId) });
  const rows = q.data ?? [];
  const contracts = useQuery({ queryKey: ['contracts', wsId], queryFn: () => contractsApi.list(wsId) });
  const stale = rows.filter((r) => r.status === 'stale' || r.contract_status === 'breached').length;
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-1.5">
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('contracts.intro')}</p>
        <HelpTip id="transforms.contract" />
      </div>
      <p className="text-[12.5px]" role="status">
        {stale ? tt('contracts.attention', { count: stale }) : tt('contracts.allGood', { count: contracts.data?.length ?? 0 })}
      </p>
      <ErrorLine error={q.error ?? contracts.error} />
      {q.isSuccess && rows.length === 0 ? (
        <EmptyState icon={ShieldCheck} title={tt('contracts.emptyTitle')} description={tt('contracts.emptyBody')} />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-700">
          <table className="w-full text-left text-[13px]">
            <thead className="bg-ink-50 text-[12px] text-ink-600 dark:bg-ink-800 dark:text-ink-300">
              <tr>
                <th className="px-3 py-2">{tt('contracts.col.dataset')}</th>
                <th className="px-3 py-2">{tt('contracts.col.freshness')}</th>
                <th className="px-3 py-2">{tt('contracts.col.asOf')}</th>
                <th className="px-3 py-2">{tt('contracts.col.contract')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-200 dark:divide-ink-700">
              {rows.map((r) => (
                <tr key={r.data_source_id}>
                  <td className="px-3 py-2">
                    <Link className="font-medium text-accent-700 hover:underline dark:text-accent-300" to={`/workspaces/${wsId}/datasets/${r.data_source_id}`}>
                      {r.name}
                    </Link>
                  </td>
                  <td className="px-3 py-2"><FreshnessPill value={r} /></td>
                  <td className="px-3 py-2 text-ink-600 dark:text-ink-300">{r.as_of ? formatDateTime(r.as_of) : '—'}</td>
                  <td className="px-3 py-2">
                    {r.contract_status ? <span className={statusPill(r.contract_status)}>{tt(`contract.status.${r.contract_status}`)}</span> : <span className="text-ink-400">{tt('contracts.none')}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
