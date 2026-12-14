import { useTranslation } from 'react-i18next';
import type { GridRow, HeaderCell, PivotResult } from '@/api/pivot';
import { formatCell, leafIsPercent } from './gridFormat';

const TH = 'border border-ink-200 bg-ink-50 px-2 py-1 text-left text-xs font-semibold dark:border-ink-700 dark:bg-ink-800';
const TD = 'border border-ink-200 px-2 py-1 text-[13px] dark:border-ink-700';

/** The grid of a pivot result: header levels with spans, data / subtotal / total rows. */
export function PivotGrid({ result }: { result: PivotResult }) {
  const { t } = useTranslation('explore');
  const dims = Math.max(result.row_dims.length, 1);
  const levels = result.header_levels.length || 1;

  const special = (s: string | null | undefined, label: string): string =>
    s === 'other' ? t('grid.other') : s === 'empty' ? t('grid.empty') : label;
  const headText = (h: HeaderCell): string => (h.total ? t('grid.total') : special(h.special, h.label));

  const keyCell = (row: GridRow, i: number): string => {
    if (row.type === 'total') return i === 0 ? t('grid.total') : '';
    const k = row.keys[i];
    if (k === undefined) return i === 0 && result.row_dims.length === 0 ? t('grid.all') : '';
    return special(row.specials?.[i], k);
  };

  return (
    <div className="overflow-auto rounded-lg border border-ink-200 dark:border-ink-700" tabIndex={0} aria-label={t('grid.label')}>
      <table className="min-w-full border-collapse" data-testid="pivot-grid">
        <thead>
          {Array.from({ length: levels }, (_, li) => (
            <tr key={li}>
              {li === 0
                ? Array.from({ length: dims }, (_, di) => (
                    <th key={`d${di}`} scope="col" rowSpan={levels} className={TH}>
                      {result.row_dims[di]?.label ?? ''}
                    </th>
                  ))
                : null}
              {(result.header_levels[li] ?? []).map((h, hi) => (
                <th key={hi} scope="col" colSpan={h.span} className={`${TH} ${h.total ? 'text-accent-700 dark:text-accent-300' : ''}`}>
                  {headText(h)}
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {result.rows.map((row, ri) => (
            <tr key={ri} className={row.type === 'data' ? '' : 'bg-ink-50 font-semibold dark:bg-ink-800/60'}>
              {Array.from({ length: dims }, (_, di) => (
                <th key={di} scope="row" className={`${TD} text-left font-medium`}>
                  {keyCell(row, di)}
                </th>
              ))}
              {row.cells.map((c, ci) => (
                <td key={ci} className={`${TD} text-right tabular-nums`}>
                  {formatCell(c, leafIsPercent(result, ci))}
                </td>
              ))}
            </tr>
          ))}
          {result.rows.length === 0 ? (
            <tr>
              <td className={`${TD} text-center text-ink-500`} colSpan={dims + Math.max(result.leaves.length, 1)}>
                {t('grid.noRows')}
              </td>
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  );
}
