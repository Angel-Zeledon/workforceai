/**
 * Leaderboard table — renders a Run's `leaderboard` field (list of dicts).
 *
 * The backend stores leaderboards as `outcome.leaderboard.reset_index().to_dict(records)`
 * which means the shape is `Array<Record<string, unknown>>` — any column set,
 * any order. This component doesn't hard-code metric names.
 *
 * First numeric column that isn't `index` / `Model` is treated as the
 * "headline" column and used for bar-graph rendering. A sort-by-column
 * header chevron lets the user re-rank.
 */

import { ChevronDown, ChevronUp } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { EMPTY_VALUE, formatFixed, formatInteger, formatNumber } from '@/i18n/format';

export interface LeaderboardProps {
  rows: Record<string, unknown>[] | null | undefined;
  className?: string;
}

function isNumber(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

function fmtCell(v: unknown): string {
  if (v == null) return EMPTY_VALUE;
  if (typeof v === 'number') {
    if (Math.abs(v) < 0.0001 && v !== 0)
      return formatNumber(v, { notation: 'scientific', maximumFractionDigits: 2 });
    if (Number.isInteger(v)) return formatInteger(v);
    return formatFixed(v, 4);
  }
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

export function Leaderboard({ rows, className }: LeaderboardProps) {
  const { t } = useTranslation('runs');
  const columns = useMemo(() => {
    if (!rows || rows.length === 0) return [] as string[];
    // Preserve the column order from the first row; that's what the engine
    // declared (index, Model, Accuracy, AUC, …).
    return Object.keys(rows[0]);
  }, [rows]);

  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortDesc, setSortDesc] = useState<boolean>(true);

  const sorted = useMemo(() => {
    if (!rows) return [] as Record<string, unknown>[];
    if (!sortKey) return rows;
    const copy = rows.slice();
    copy.sort((a, b) => {
      const va = a[sortKey];
      const vb = b[sortKey];
      if (isNumber(va) && isNumber(vb)) return sortDesc ? vb - va : va - vb;
      return sortDesc
        ? String(vb).localeCompare(String(va))
        : String(va).localeCompare(String(vb));
    });
    return copy;
  }, [rows, sortKey, sortDesc]);

  if (!rows || rows.length === 0) {
    return (
      <p className={`text-sm text-ink-500 dark:text-ink-400 ${className ?? ''}`}>
        {t('leaderboard.empty')}
      </p>
    );
  }

  const toggleSort = (k: string) => {
    if (sortKey === k) setSortDesc((d) => !d);
    else {
      setSortKey(k);
      setSortDesc(true);
    }
  };

  return (
    <div className={`card overflow-hidden p-0 ${className ?? ''}`}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-white text-ink-500 dark:text-ink-400 dark:bg-ink-900">
            <tr>
              {columns.map((c) => (
                <th
                  key={c}
                  className="px-4 py-2 text-left font-medium whitespace-nowrap cursor-pointer select-none hover:text-ink-900 dark:hover:text-ink-50 transition-colors"
                  onClick={() => toggleSort(c)}
                >
                  <span className="inline-flex items-center gap-1">
                    {c}
                    {sortKey === c && (
                      <span className="text-accent-600 dark:text-accent-400">
                        {sortDesc ? (
                          <ChevronDown className="h-3 w-3" aria-hidden />
                        ) : (
                          <ChevronUp className="h-3 w-3" aria-hidden />
                        )}
                      </span>
                    )}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="text-ink-800 dark:text-ink-100">
            {sorted.map((r, i) => (
              <tr
                key={i}
                className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40 transition-colors"
              >
                {columns.map((c) => {
                  const v = r[c];
                  const isNum = isNumber(v);
                  const isModelCol = c === 'Model' || c === 'index';
                  return (
                    <td
                      key={c}
                      className={`px-4 py-2 whitespace-nowrap ${
                        isNum
                          ? 'font-mono tabular-nums text-right'
                          : isModelCol
                            ? 'font-medium text-ink-900 dark:text-ink-50'
                            : ''
                      }`}
                    >
                      {fmtCell(v)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
