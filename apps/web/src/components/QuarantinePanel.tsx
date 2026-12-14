/** Rows a suite set aside: review, release or discard them, or save a clean copy of the data. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { errorMessage } from '@/api/errors';
import { datavalApi, type Suite } from '@/api/dataval';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

export function QuarantinePanel({ suite, canWrite, workspaceId }: { suite: Suite; canWrite: boolean; workspaceId?: string }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const key = ['validation-quarantine', suite.id];
  const list = useQuery({ queryKey: key, queryFn: () => datavalApi.quarantine(suite.id, 'open') });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['validation-suites'] });
  };
  const resolve = useMutation({
    mutationFn: (v: { status: 'released' | 'discarded'; ids?: string[] }) => datavalApi.resolveQuarantine(suite.id, v.status, v.ids),
    onSuccess: refresh,
  });
  const [copy, setCopy] = useState<{ id: string; name: string; rows: number; removed: number } | null>(null);
  const clean = useMutation({
    mutationFn: () => datavalApi.cleanCopy(suite.id),
    onSuccess: (r) => setCopy({ id: r.data_source_id, name: r.name, rows: r.rows, removed: r.removed }),
  });
  const items = list.data?.items ?? [];
  const error = resolve.error ?? clean.error ?? list.error;

  return (
    <section className="space-y-2" data-testid="quarantine-panel">
      <h4 className="text-xs font-medium text-ink-500">
        <WithHelp id="data.quarantine">{t('validation.quarantine.title')}</WithHelp>
      </h4>
      {list.data ? (
        <p className="text-xs text-ink-500">
          {t('validation.quarantine.counts', {
            open: formatInteger(list.data.counts.open),
            released: formatInteger(list.data.counts.released),
            discarded: formatInteger(list.data.counts.discarded),
          })}
          {list.data.cap !== null
            ? ` · ${t('validation.quarantine.cap', { used: formatInteger(list.data.open_in_workspace), cap: formatInteger(list.data.cap) })}`
            : ''}
        </p>
      ) : null}
      {list.isSuccess && items.length === 0 ? <p className="text-sm text-ink-500">{t('validation.quarantine.none')}</p> : null}
      {items.length > 0 ? (
        <div className="max-h-64 overflow-auto">
          <table className="w-full text-xs">
            <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
              <tr>
                <th className="px-2 py-1 text-left font-medium">{t('validation.quarantine.row')}</th>
                <th className="px-2 py-1 text-left font-medium">{t('validation.quarantine.why')}</th>
                {canWrite ? <th className="px-2 py-1" /> : null}
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.id} className="border-t border-ink-200 align-top dark:border-ink-800">
                  <td className="px-2 py-1">
                    <code className="break-all">{JSON.stringify(r.row).slice(0, 160)}</code>
                  </td>
                  <td className="px-2 py-1 text-ink-600 dark:text-ink-300">
                    {r.reasons.map((x) => x.type).join(', ')}
                  </td>
                  {canWrite ? (
                    <td className="whitespace-nowrap px-2 py-1">
                      <Button variant="ghost" onClick={() => resolve.mutate({ status: 'released', ids: [r.id] })}>
                        {t('validation.quarantine.release')}
                      </Button>
                      <Button variant="ghost" onClick={() => resolve.mutate({ status: 'discarded', ids: [r.id] })}>
                        {t('validation.quarantine.discard')}
                      </Button>
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {canWrite ? (
        <div className="flex flex-wrap gap-2">
          <Button disabled={resolve.isPending || items.length === 0} onClick={() => resolve.mutate({ status: 'discarded' })}>
            {t('validation.quarantine.discardAll')}
          </Button>
          <Button disabled={clean.isPending} onClick={() => clean.mutate()}>
            {clean.isPending ? t('validation.quarantine.copying') : t('validation.quarantine.cleanCopy')}
          </Button>
        </div>
      ) : null}
      {copy ? (
        <p role="status" className="text-xs text-success-700 dark:text-success-400">
          {t('validation.quarantine.copied', { name: copy.name, rows: formatInteger(copy.rows), removed: formatInteger(copy.removed) })}{' '}
          {workspaceId ? (
            <Link className="underline" to={`/workspaces/${workspaceId}/datasets/${copy.id}`}>
              {t('validation.quarantine.openCopy')}
            </Link>
          ) : null}
        </p>
      ) : null}
      {error ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(error)}</p> : null}
    </section>
  );
}
