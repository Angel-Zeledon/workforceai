/**
 * A logged table of a run (CSV, TSV, JSON lines, `{columns, data}`): text search, one column filter, sort and
 * paging are done by the server, so a table of many thousand rows stays light. A cell that points at an image of
 * the run is drawn as a thumbnail.
 */
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowDown, ArrowUp } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trackingV2Api } from '@/api/tracking';
import { trackingBoardsApi, type TableCell } from '@/api/trackingBoards';

const PAGE = 25;

export function TableViewer({ runId, path }: { runId: string; path: string }) {
  const { t } = useTranslation('boards');
  const [q, setQ] = useState('');
  const [col, setCol] = useState('');
  const [op, setOp] = useState('contains');
  const [val, setVal] = useState('');
  const [sort, setSort] = useState<string | undefined>();
  const [desc, setDesc] = useState(false);
  const [offset, setOffset] = useState(0);
  const where = col && val ? [`${col}:${op}:${val}`] : undefined;

  const page = useQuery({
    queryKey: ['tracking-table', runId, path, q, where?.join('|'), sort, desc, offset],
    queryFn: () => trackingBoardsApi.table(runId, path, { q: q || undefined, where, sort, desc, offset, limit: PAGE }),
    placeholderData: (prev) => prev,
    retry: false,
  });
  useEffect(() => setOffset(0), [q, col, op, val, sort, desc]);

  if (page.isError)
    return (
      <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
        {errorMessage(page.error)}
      </p>
    );
  const d = page.data;
  const columns = d?.columns ?? [];
  const clickSort = (c: string) => {
    if (sort === c) setDesc(!desc);
    else {
      setSort(c);
      setDesc(false);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <label className="field">
          <span className="muted small">{t('table.search')}</span>
          <input className="input" value={q} maxLength={200} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label className="field">
          <span className="muted small">{t('table.filterColumn')}</span>
          <select className="input" value={col} onChange={(e) => setCol(e.target.value)}>
            <option value="">{t('table.noFilter')}</option>
            {columns.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        {col && (
          <>
            <label className="field">
              <span className="muted small">{t('table.operator')}</span>
              <select className="input" value={op} onChange={(e) => setOp(e.target.value)}>
                {(['contains', 'eq', 'ne', 'gt', 'ge', 'lt', 'le'] as const).map((o) => (
                  <option key={o} value={o}>
                    {t(`table.ops.${o}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span className="muted small">{t('table.value')}</span>
              <input className="input" value={val} maxLength={200} onChange={(e) => setVal(e.target.value)} />
            </label>
          </>
        )}
      </div>
      {!d ? (
        <p className="text-sm text-ink-500">{t('table.loading')}</p>
      ) : (
        <>
          <div className="max-h-96 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-ink-50 dark:bg-ink-900">
                <tr>
                  {columns.map((c) => (
                    <th key={c} className="whitespace-nowrap px-3 py-1.5 text-left font-medium" aria-sort={sort === c ? (desc ? 'descending' : 'ascending') : 'none'}>
                      <button type="button" className="inline-flex items-center gap-1 hover:underline" onClick={() => clickSort(c)}>
                        {c}
                        {sort === c && (desc ? <ArrowDown className="h-3 w-3" aria-hidden /> : <ArrowUp className="h-3 w-3" aria-hidden />)}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.rows.map((r, i) => (
                  <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
                    {r.map((c, j) => (
                      <td key={j} className="whitespace-nowrap px-3 py-1 font-mono">
                        <Cell runId={runId} value={c} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between text-xs text-ink-500">
            <span>{t('table.count', { matched: d.matched, total: d.total })}</span>
            <span className="inline-flex gap-2">
              <button type="button" className="btn-secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                {t('table.prev')}
              </button>
              <button type="button" className="btn-secondary" disabled={offset + PAGE >= d.matched} onClick={() => setOffset(offset + PAGE)}>
                {t('table.next')}
              </button>
            </span>
          </div>
        </>
      )}
    </div>
  );
}

function Cell({ runId, value }: { runId: string; value: TableCell }) {
  const [src, setSrc] = useState<string | null>(null);
  const ref = value !== null && typeof value === 'object' ? value : null;
  const isImage = !!ref && /\.(png|jpe?g|gif|webp)$/i.test(ref.filepath);
  useEffect(() => {
    if (!ref || !isImage) return;
    let url: string | null = null;
    let alive = true;
    trackingV2Api
      .rawBlob(runId, ref.filepath)
      .then((b) => {
        if (!alive) return;
        url = URL.createObjectURL(b);
        setSrc(url);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [runId, ref, isImage]);
  if (ref) return isImage && src ? <img src={src} alt={ref.filepath} className="h-12 rounded" /> : <span>{ref.filepath}</span>;
  return <>{value === null ? '' : String(value)}</>;
}
