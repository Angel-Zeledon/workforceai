import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ChevronRight, Table2 } from 'lucide-react';
import { queriesApi } from '@/api/endpoints';
import { HelpTip } from '@/components/ui/HelpTip';
import type { QueryColumn, QuerySchema, QuerySource } from '@/api/queryTypes';

interface Props {
  wsId: string;
  source: QuerySource;
  onInsert: (text: string) => void;
  onTable: (table: string, columns: QueryColumn[]) => void;
}

function TableRow({ wsId, source, table, columns, onInsert, onTable }: Props & { table: string; columns: QueryColumn[] | null }) {
  const { t } = useTranslation('queries');
  const [open, setOpen] = useState(false);
  // An upload brings its columns with the table; a connection loads them on the first open.
  const cols = useQuery({
    queryKey: ['query-columns', wsId, source.connection_id, table],
    queryFn: () => queriesApi.columns(wsId, source.connection_id!, table),
    enabled: open && columns === null && !!source.connection_id,
    retry: false,
  });
  const list = columns ?? cols.data ?? [];
  return (
    <li>
      <div className="flex items-center gap-1">
        <button
          type="button"
          aria-label={t('schema.open', { name: table })}
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
            if (!open && list.length) onTable(table, list);
          }}
          className="rounded p-0.5 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
        >
          <ChevronRight className={`h-3.5 w-3.5 transition-transform ${open ? 'rotate-90' : ''}`} />
        </button>
        <button
          type="button"
          title={t('schema.insert', { name: table })}
          onClick={() => {
            onInsert(table);
            if (list.length) onTable(table, list);
          }}
          className="flex min-w-0 items-center gap-1.5 truncate text-left text-[13px] text-ink-800 hover:underline dark:text-ink-100"
        >
          <Table2 className="h-3.5 w-3.5 shrink-0 text-ink-400" />
          <span className="truncate">{table}</span>
        </button>
      </div>
      {open ? (
        <ul className="ml-6 mt-0.5 space-y-0.5">
          {cols.isError ? <li className="text-xs text-red-600">{t('schema.columnsFailed')}</li> : null}
          {list.map((c) => (
            <li key={c.name}>
              <button
                type="button"
                title={t('schema.insert', { name: c.name })}
                onClick={() => onInsert(c.name)}
                className="flex w-full items-center justify-between gap-2 text-left text-xs text-ink-600 hover:underline dark:text-ink-300"
              >
                <span className="truncate">{c.name}</span>
                <span className="shrink-0 text-[10px] text-ink-400">{c.type}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

/** Tables (and, once opened, columns) of the chosen source; a click inserts the name in the editor. */
export function SchemaSidebar(props: Props) {
  const { t } = useTranslation('queries');
  const { wsId, source } = props;
  const schema = useQuery<QuerySchema>({
    queryKey: ['query-schema', wsId, source.connection_id ?? null, source.data_source_id ?? null],
    queryFn: () => queriesApi.schema(wsId, source),
    enabled: !!(source.connection_id || source.data_source_id),
    retry: false,
  });
  return (
    <section aria-labelledby="query-schema" className="space-y-2">
      <h3 id="query-schema" className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('schema.title')} <HelpTip id="data.queryTables" />
      </h3>
      {schema.isError ? <p className="text-xs text-red-600">{t('schema.loadFailed')}</p> : null}
      {schema.data && schema.data.tables.length === 0 ? <p className="text-xs text-ink-500">{t('schema.empty')}</p> : null}
      <ul className="max-h-72 space-y-1 overflow-auto">
        {(schema.data?.tables ?? []).map((tb) => (
          <TableRow key={tb.name} {...props} table={tb.name} columns={tb.columns} />
        ))}
      </ul>
      {schema.data?.truncated ? <p className="text-xs text-ink-500">{t('schema.more')}</p> : null}
    </section>
  );
}
