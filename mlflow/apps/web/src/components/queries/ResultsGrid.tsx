import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Copy, Download } from 'lucide-react';
import type { QueryResult } from '@/api/queryTypes';
import { Button } from '@/components/ui/Button';
import { formatInteger, formatNumber } from '@/i18n/format';
import { cellText, isNumericType } from './queryUtils';
import { copyText } from '@/lib/copyText';

function csvCell(v: unknown): string {
  const s = cellText(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

/** The rows of a run: typed columns (numbers right-aligned), the cut-off notice and a CSV copy. */
export function ResultsGrid({ result }: { result: QueryResult | null }) {
  const { t } = useTranslation('queries');
  const [copied, setCopied] = useState(false);
  if (!result) return <p className="text-sm text-ink-500">{t('results.empty')}</p>;
  const csv = () => {
    const lines = [result.columns.map((c) => csvCell(c.name)).join(',')];
    for (const r of result.rows) lines.push(r.map(csvCell).join(','));
    return lines.join('\n');
  };
  const copy = () => {
    void copyText(csv()).then(setCopied);
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob(['\ufeff' + csv()], { type: 'text/csv;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'query-results.csv';
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-500">
        <span>{t('results.rows', { n: formatInteger(result.row_count) })}</span>
        <span>{t('results.elapsed', { ms: formatInteger(result.elapsed_ms) })}</span>
        {result.rows.length > 0 ? (
          <>
            <Button icon={Download} onClick={download}>
              {t('results.downloadCsv')}
            </Button>
            <Button icon={Copy} onClick={copy}>
              {copied ? t('results.copied') : t('results.copyCsv')}
            </Button>
          </>
        ) : null}
      </div>
      {result.truncated ? (
        <p role="status" className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          {t('results.truncated', { n: formatInteger(result.row_limit) })}
        </p>
      ) : null}
      {result.source_truncated ? (
        <p role="status" className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          {t('results.sourceCut')}
        </p>
      ) : null}
      {result.rows.length === 0 ? (
        <p className="text-sm text-ink-500">{t('results.noRows')}</p>
      ) : (
        <div className="max-h-[28rem] overflow-auto rounded-lg border border-[#ececef] dark:border-ink-800">
          <table className="w-full border-collapse text-[13px]">
            <thead className="sticky top-0 bg-ink-50 dark:bg-ink-900">
              <tr>
                {result.columns.map((c) => (
                  <th
                    key={c.name}
                    scope="col"
                    className={`whitespace-nowrap px-2.5 py-1.5 font-semibold text-ink-700 dark:text-ink-200 ${isNumericType(c.type) ? 'text-right' : 'text-left'}`}
                  >
                    {c.name}
                    <span className="ml-1 text-[10px] font-normal text-ink-400">{c.type}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, i) => (
                <tr key={i} className="border-t border-[#f1f1f3] dark:border-ink-800">
                  {row.map((v, j) => (
                    <td
                      key={j}
                      className={`whitespace-nowrap px-2.5 py-1 ${isNumericType(result.columns[j]?.type ?? 'text') ? 'text-right tabular-nums' : ''} ${v === null ? 'text-ink-300' : 'text-ink-800 dark:text-ink-100'}`}
                    >
                      {v === null ? '' : cellText(v, (n) => formatNumber(n, { maximumFractionDigits: 6 }))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
