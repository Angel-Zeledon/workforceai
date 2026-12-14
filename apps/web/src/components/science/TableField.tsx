/** A `table` param: paste CSV/TSV (parsed in the browser) or pick a workspace dataset and columns. */
import { useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { dataSourcesApi } from '@/api/endpoints';
import type { ToolParam } from '@/api/science';
import { HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';
import type { TableState } from './formState';
import { INPUT } from './styles';
import { parseTable } from './tablePaste';

export function TableField({
  id,
  wsId,
  param,
  value,
  onChange,
  disabled,
  head,
  error,
  datasetColumns,
}: {
  id: string;
  wsId: string;
  param: ToolParam;
  value: TableState;
  onChange: (v: unknown) => void;
  disabled?: boolean;
  head: ReactNode;
  error: ReactNode;
  datasetColumns?: string[];
}) {
  const { t } = useTranslation('science');
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId && value.mode === 'dataset',
  });
  const set = (p: Partial<TableState>) => onChange({ ...value, ...p });
  const parsed = value.mode === 'paste' ? parseTable(value.text) : null;
  const cols = datasetColumns ?? [];

  return (
    <div>
      {head}
      <div className="mb-2 flex items-center gap-1">
        <SegmentedControl<'paste' | 'dataset'>
          aria-label={t('table.source')}
          value={value.mode}
          onChange={(mode) => set({ mode })}
          options={[
            { value: 'paste', label: t('table.paste'), disabled },
            { value: 'dataset', label: t('table.dataset'), disabled },
          ]}
        />
        <HelpTip id="science.tableInput" />
      </div>
      {value.mode === 'paste' ? (
        <>
          <textarea
            id={id}
            rows={6}
            spellCheck={false}
            disabled={disabled}
            value={value.text}
            placeholder={t('table.placeholder')}
            onChange={(e) => set({ text: e.target.value })}
            className={`${INPUT} font-mono`}
          />
          {parsed ? (
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">
              {t('table.parsed', { rows: formatInteger(parsed.rows), cols: parsed.names.length, names: parsed.names.slice(0, 8).join(', ') })}
            </p>
          ) : null}
        </>
      ) : (
        <div className="space-y-2">
          <Select
            id={id}
            value={value.datasetId}
            disabled={disabled}
            onChange={(datasetId) => set({ datasetId, select: [] })}
            options={[{ value: '', label: t('table.pickDataset') }, ...(sources.data ?? []).map((d) => ({ value: d.id, label: d.name }))]}
          />
          {value.datasetId ? (
            cols.length ? (
              <fieldset>
                <legend className="mb-1 text-xs text-ink-500 dark:text-ink-400">{t('table.pickColumns', { name: param.name })}</legend>
                <div className="flex flex-wrap gap-x-4 gap-y-1">
                  {cols.map((n) => (
                    <label key={n} className="inline-flex items-center gap-1.5 text-[13px]">
                      <input
                        type="checkbox"
                        disabled={disabled}
                        checked={value.select.includes(n)}
                        onChange={(e) => set({ select: e.target.checked ? [...value.select, n] : value.select.filter((x) => x !== n) })}
                      />
                      {n}
                    </label>
                  ))}
                </div>
                <p className="mt-1 text-[11px] text-ink-500 dark:text-ink-400">{t('table.allIfNone')}</p>
              </fieldset>
            ) : (
              <p className="text-xs text-ink-500 dark:text-ink-400">{t('table.loadingColumns')}</p>
            )
          ) : null}
        </div>
      )}
      {error}
    </div>
  );
}
