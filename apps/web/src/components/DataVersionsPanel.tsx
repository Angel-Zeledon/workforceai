/** Versions of one data source: hash, rows, parent, and a comparison of two of them. */

import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { datavalApi } from '@/api/dataval';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';

export function DataVersionsPanel({ dataSourceId }: { dataSourceId: string }) {
  const { t } = useTranslation('data');
  const versions = useQuery({
    queryKey: ['dataset-versions', dataSourceId],
    queryFn: () => datavalApi.versions(dataSourceId),
  });
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [key, setKey] = useState('');
  const list = versions.data?.versions ?? [];
  const options = list.map((v) => ({ value: v.id, label: t('versions.option', { version: v.version }) }));
  // The boxes show the newest two versions until the user picks; compare exactly what they show.
  const fromId = from || list[1]?.id || '';
  const toId = to || list[0]?.id || '';
  const diff = useMutation({
    mutationFn: () => datavalApi.diff(dataSourceId, fromId, toId, key),
  });
  const d = diff.data;
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-500">
        <WithHelp id="data.datasetVersion">{t('versions.intro')}</WithHelp>
      </p>
      {versions.isPending && <p className="text-sm text-ink-500">{t('validation.loading')}</p>}
      {versions.error && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(versions.error)}</p>
      )}
      {versions.data && list.length === 0 && <p className="text-sm text-ink-500">{t('versions.empty')}</p>}
      {list.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-xs">
            <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
              <tr>
                {(['version', 'rows', 'columns', 'hash', 'parent', 'when'] as const).map((c) => (
                  <th key={c} className="px-3 py-1.5 text-left font-medium">{t(`versions.col.${c}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.map((v) => (
                <tr key={v.id} className="border-t border-ink-200 dark:border-ink-800">
                  <td className="px-3 py-1.5">
                    v{v.version}{' '}
                    {v.id === versions.data?.active_id && <span className="pill-success">{t('versions.active')}</span>}{' '}
                    {v.status === 'held' && <span className="pill-warn">{t('versions.held')}</span>}
                  </td>
                  <td className="px-3 py-1.5">{v.row_count == null ? '–' : formatInteger(v.row_count)}</td>
                  <td className="px-3 py-1.5">{v.column_count}</td>
                  <td className="px-3 py-1.5"><code>{v.content_hash ? v.content_hash.slice(0, 10) : '–'}</code></td>
                  <td className="px-3 py-1.5">{v.parent_id ? `v${list.find((x) => x.id === v.parent_id)?.version ?? '?'}` : '–'}</td>
                  <td className="px-3 py-1.5 text-ink-500">{formatDateTime(v.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.length > 1 && (
        <section className="card space-y-3">
          <h3 className="text-sm font-semibold">{t('versions.compare')}</h3>
          <div className="grid gap-2 sm:grid-cols-3">
            <label className="text-xs">
              <span className="mb-0.5 block text-ink-500">{t('versions.from')}</span>
              <Select aria-label={t('versions.from')} options={options} value={fromId} onChange={setFrom} />
            </label>
            <label className="text-xs">
              <span className="mb-0.5 block text-ink-500">{t('versions.to')}</span>
              <Select aria-label={t('versions.to')} options={options} value={toId} onChange={setTo} />
            </label>
            <label className="text-xs">
              <span className="mb-0.5 block text-ink-500">{t('versions.key')}</span>
              <input
                className="input"
                value={key}
                placeholder={t('versions.keyPlaceholder')}
                onChange={(e) => setKey(e.target.value)}
              />
            </label>
          </div>
          <Button variant="primary" disabled={diff.isPending} onClick={() => diff.mutate()}>
            {t('versions.run')}
          </Button>
          {diff.error && <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(diff.error)}</p>}
          {d && (
            <div className="space-y-2 text-sm">
              <p>
                {d.identical
                  ? t('versions.identical')
                  : t('versions.rowsChange', { from: d.rows.from ?? '–', to: d.rows.to ?? '–' })}
              </p>
              {d.schema_changes.length > 0 && (
                <ul className="list-disc pl-5 text-xs">
                  {d.schema_changes.map((c) => (
                    <li key={`${c.kind}-${c.column}`}>{t(`versions.change.${c.kind}`, { column: c.column, to: c.to_column ?? '', defaultValue: `${c.kind} ${c.column}` })}</li>
                  ))}
                </ul>
              )}
              {d.row_diff.available ? (
                <p className="text-xs">
                  {t('versions.rowDiff', { added: d.row_diff.added, removed: d.row_diff.removed, changed: d.row_diff.changed })}
                </p>
              ) : (
                <p className="text-xs text-ink-500">{t(`versions.noRowDiff.${d.row_diff.reason ?? 'no_key'}`, { defaultValue: t('versions.noRowDiff.no_key') })}</p>
              )}
              {d.stats.available && (d.stats.changes?.length ?? 0) > 0 && (
                <p className="text-xs text-ink-500">
                  {t('versions.statsChanged', { columns: d.stats.changes?.map((c) => c.column).join(', ') })}
                </p>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
