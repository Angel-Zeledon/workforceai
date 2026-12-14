import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { connectorsApi } from '@/api/connectorsApi';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';

function TableColumns({
  workspaceId,
  connectionId,
  table,
  sampleBased,
}: {
  workspaceId: string;
  connectionId: string;
  table: string;
  sampleBased: boolean;
}) {
  const { t } = useTranslation('connectors');
  const q = useQuery({
    queryKey: ['connection-describe', workspaceId, connectionId, table],
    queryFn: () => connectorsApi.describe(workspaceId, connectionId, table),
    retry: false,
  });
  if (q.isLoading) return <p className="text-xs text-ink-500">{t('schema.describing')}</p>;
  if (q.error) return <p className="error">{errorMessage(q.error)}</p>;
  const cols = q.data?.columns ?? [];
  if (cols.length === 0) return <p className="text-xs text-ink-500">{t('schema.noColumns')}</p>;
  return (
    <div className="overflow-x-auto">
      {sampleBased && (
        <p className="mb-1 text-xs text-ink-500">
          <WithHelp id="connectors.sample_schema">{t('schema.sampleNote')}</WithHelp>
        </p>
      )}
      <table className="w-full text-left text-xs">
        <thead>
          <tr>
            <th scope="col" className="py-1 pr-3">
              <WithHelp id="connectors.column_name">{t('schema.column')}</WithHelp>
            </th>
            <th scope="col" className="py-1 pr-3">
              <WithHelp id="connectors.column_type">{t('schema.type')}</WithHelp>
            </th>
            <th scope="col" className="py-1">
              <WithHelp id="connectors.column_nullable">{t('schema.nullable')}</WithHelp>
            </th>
          </tr>
        </thead>
        <tbody>
          {cols.map((c, i) => (
            <tr key={`${c.name}-${i}`} className="border-t border-ink-100 dark:border-ink-800">
              <td className="py-1 pr-3 font-mono">{c.name}</td>
              <td className="py-1 pr-3">{c.dtype}</td>
              <td className="py-1">{c.nullable === false ? t('schema.no') : t('schema.yes')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export interface SchemaBrowserProps {
  workspaceId: string;
  connectionId: string;
  tables: string[];
  /** Collections (NoSQL) instead of tables: wording and sample-based note. */
  collection: boolean;
  selected: string;
  onPick: (name: string) => void;
}

/** Lists what a connection can read; a row opens to its columns (a catalogue query or a sample). */
export function SchemaBrowser({
  workspaceId,
  connectionId,
  tables,
  collection,
  selected,
  onPick,
}: SchemaBrowserProps) {
  const { t } = useTranslation('connectors');
  const [open, setOpen] = useState<string | null>(null);
  const target = t(collection ? 'target.collection' : 'target.table');
  return (
    <div>
      <div className="flex items-center gap-1">
        <span className="field">{t('schema.title')}</span>
        <HelpTip id="connectors.schema_browser" />
      </div>
      {tables.length === 0 ? (
        <p className="text-sm text-ink-500">{t('schema.empty')}</p>
      ) : (
        <ul className="max-h-72 space-y-1 overflow-y-auto rounded-lg border border-ink-200 p-2 dark:border-ink-700">
          {tables.map((name) => {
            const expanded = open === name;
            return (
              <li key={name} className="text-sm">
                <div className="flex items-center justify-between gap-2">
                  <button
                    type="button"
                    className={`truncate text-left font-mono text-xs ${
                      selected === name ? 'font-bold text-accent-700 dark:text-accent-300' : ''
                    }`}
                    aria-pressed={selected === name}
                    title={t('schema.pick', { target })}
                    onClick={() => onPick(name)}
                  >
                    {name}
                  </button>
                  <button
                    type="button"
                    className="shrink-0 text-xs text-accent-700 hover:underline dark:text-accent-300"
                    aria-expanded={expanded}
                    aria-label={`${expanded ? t('schema.hide') : t('schema.show')}: ${name}`}
                    onClick={() => setOpen(expanded ? null : name)}
                  >
                    {expanded ? t('schema.hide') : t('schema.show')}
                  </button>
                </div>
                {expanded && (
                  <div className="mt-1 pl-2">
                    <TableColumns
                      workspaceId={workspaceId}
                      connectionId={connectionId}
                      table={name}
                      sampleBased={collection}
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {selected && (
        <p className="mt-1 text-xs text-ink-500">{t('schema.selected', { name: selected })}</p>
      )}
    </div>
  );
}
