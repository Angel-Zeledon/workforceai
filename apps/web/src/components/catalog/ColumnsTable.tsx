/** Columns of a dataset: what each means, how sensitive it is, which glossary terms define it. */
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { catalogApi, SENSITIVITY_CLASSES } from '@/api/catalog';
import type { ColumnInfo, SensitivityClass, TermRef } from '@/api/catalog';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { ErrorLine, SensitivityBadge, inputCls } from './common';
import { useC } from './helpers';

function DescriptionCell({ dataSourceId, column, canWrite, onSaved }: { dataSourceId: string; column: ColumnInfo; canWrite: boolean; onSaved: () => void }) {
  const c = useC();
  const [text, setText] = useState(column.description ?? '');
  const save = useMutation({
    mutationFn: (description: string) => catalogApi.putColumn(dataSourceId, column.name, { description: description.trim() || null }),
    onSuccess: onSaved,
  });
  if (!canWrite) return <span className="text-ink-700 dark:text-ink-200">{column.description ?? '—'}</span>;
  return (
    <div className="space-y-0.5">
      <input
        className={inputCls}
        value={text}
        maxLength={1000}
        aria-label={c('columns.descriptionOf', { name: column.name })}
        placeholder={c('columns.descriptionPlaceholder')}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => {
          if (text.trim() !== (column.description ?? '')) save.mutate(text);
        }}
      />
      <ErrorLine error={save.error} />
    </div>
  );
}

export function ColumnsTable({
  dataSourceId,
  columns,
  canWrite,
  termOptions,
}: {
  dataSourceId: string;
  columns: ColumnInfo[];
  canWrite: boolean;
  termOptions: TermRef[];
}) {
  const c = useC();
  const qc = useQueryClient();
  const refresh = () => void qc.invalidateQueries({ queryKey: ['catalog'] });
  const sens = useMutation({
    mutationFn: ({ name, value }: { name: string; value: SensitivityClass | null }) =>
      catalogApi.putColumn(dataSourceId, name, { sensitivity: value }),
    onSuccess: refresh,
  });
  const link = useMutation({
    mutationFn: ({ term, column }: { term: string; column: string }) => catalogApi.linkTerm(term, 'column', column),
    onSuccess: refresh,
  });
  const unlink = useMutation({
    mutationFn: ({ term, column }: { term: string; column: string }) => catalogApi.unlinkTerm(term, 'column', column),
    onSuccess: refresh,
  });
  const sensOptions = [{ value: '', label: c('sens.none') }, ...SENSITIVITY_CLASSES.map((x) => ({ value: x, label: c(`sens.${x}`) }))];

  if (columns.length === 0) return <p className="text-[13px] text-ink-500">{c('columns.empty')}</p>;
  return (
    <div className="space-y-1">
      <ErrorLine error={sens.error ?? link.error ?? unlink.error} />
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="border-b border-ink-200 text-[12px] text-ink-500 dark:border-ink-700">
              <th scope="col" className="py-1.5 pr-3 font-medium">
                {c('columns.name')}
              </th>
              <th scope="col" className="py-1.5 pr-3 font-medium">
                <span className="inline-flex items-center gap-1">
                  {c('columns.description')}
                  <HelpTip id="catalog.columnDescription" />
                </span>
              </th>
              <th scope="col" className="py-1.5 pr-3 font-medium">
                <span className="inline-flex items-center gap-1">
                  {c('columns.sensitivity')}
                  <HelpTip id="catalog.sensitivityClass" />
                </span>
              </th>
              <th scope="col" className="py-1.5 font-medium">
                <span className="inline-flex items-center gap-1">
                  {c('columns.terms')}
                  <HelpTip id="catalog.columnTerms" />
                </span>
              </th>
            </tr>
          </thead>
          <tbody>
            {columns.map((col) => {
              const free = termOptions.filter((t) => !col.terms.some((x) => x.id === t.id));
              return (
                <tr key={col.id} className={`border-b border-ink-100 align-top dark:border-ink-800 ${col.present ? '' : 'opacity-60'}`}>
                  <td className="py-2 pr-3">
                    <span className="font-mono text-[12.5px] text-ink-900 dark:text-ink-50">{col.name}</span>
                    <span className="block text-[11.5px] text-ink-500">
                      {col.dtype ?? '—'}
                      {col.present ? '' : ` · ${c('columns.removed')}`}
                    </span>
                  </td>
                  <td className="min-w-[14rem] py-2 pr-3">
                    <DescriptionCell dataSourceId={dataSourceId} column={col} canWrite={canWrite} onSaved={refresh} />
                  </td>
                  <td className="min-w-[10rem] py-2 pr-3">
                    {canWrite ? (
                      <Select
                        aria-label={c('columns.sensitivityOf', { name: col.name })}
                        value={col.sensitivity ?? ''}
                        options={sensOptions}
                        onChange={(v) => sens.mutate({ name: col.name, value: (v || null) as SensitivityClass | null })}
                      />
                    ) : (
                      <SensitivityBadge value={col.sensitivity} />
                    )}
                    {col.sensitivity_source && col.sensitivity_source !== 'manual' ? (
                      <span className="mt-0.5 block text-[11px] text-ink-500">{c(`columns.from.${col.sensitivity_source}`)}</span>
                    ) : null}
                  </td>
                  <td className="min-w-[11rem] py-2">
                    <div className="flex flex-wrap items-center gap-1">
                      {col.terms.map((t) => (
                        <span key={t.id} className="pill-accent inline-flex items-center gap-1">
                          {t.name}
                          {canWrite ? (
                            <button
                              type="button"
                              aria-label={c('columns.unlinkTerm', { term: t.name, name: col.name })}
                              className="text-[11px] leading-none"
                              onClick={() => unlink.mutate({ term: t.id, column: col.id })}
                            >
                              ×
                            </button>
                          ) : null}
                        </span>
                      ))}
                    </div>
                    {canWrite && free.length > 0 ? (
                      <Select
                        className="mt-1"
                        aria-label={c('columns.addTermTo', { name: col.name })}
                        value=""
                        options={[{ value: '', label: c('columns.addTerm') }, ...free.map((t) => ({ value: t.id, label: t.name }))]}
                        onChange={(v) => v && link.mutate({ term: v, column: col.id })}
                      />
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
