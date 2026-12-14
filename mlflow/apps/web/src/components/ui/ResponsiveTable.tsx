/**
 * Table on desktop, one card per row on phones (below Tailwind `md`, 768px).
 *
 * Wide tables force sideways scrolling on a phone, which hides the columns
 * that matter. Here each row becomes a card: the `primary` column is the
 * card's title line, the others are label / value pairs and `actions` sit at
 * the bottom with 44px touch targets. Only one of the two layouts is mounted.
 * jsdom (no matchMedia) renders the desktop table.
 *
 * Usage:
 *   <ResponsiveTable
 *     label={t('alerts.title')}
 *     rows={rules}
 *     rowKey={(r) => r.id}
 *     columns={[
 *       { key: 'name', header: t('alerts.name'), cell: (r) => r.name, primary: true },
 *       { key: 'when', header: t('alerts.lastFired'), cell: (r) => fmt(r.last_fired_at) },
 *     ]}
 *     actions={(r) => <button ...>{t('alerts.pause')}</button>}
 *   />
 */
import type { ReactNode } from 'react';
import { useIsDesktop } from '@/hooks/useMediaQuery';

export interface ResponsiveColumn<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** Card title (first one wins; with none, the first column is the title). */
  primary?: boolean;
  /** Leave the column out of the card (it stays in the table). */
  hideOnCard?: boolean;
  /** Plain-text label on the card when `header` is not a string (e.g. has a "?" help). */
  cardLabel?: string;
  align?: 'left' | 'right';
  className?: string;
}

export interface ResponsiveTableProps<T> {
  columns: readonly ResponsiveColumn<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  /** Accessible name of the table / list. */
  label: string;
  /** Right-most cell on the table, button row on the card. */
  actions?: (row: T) => ReactNode;
  /** Header of the actions column (screen readers only). */
  actionsLabel?: string;
  /** Extra classes on the row / card (e.g. to tint a failing row). */
  rowClassName?: (row: T) => string | undefined;
  /** Force a layout (tests, stories). Default: by viewport. */
  mode?: 'auto' | 'table' | 'cards';
  className?: string;
}

const TH = 'px-4 py-2 font-medium';
const TD = 'px-4 py-2';

export function ResponsiveTable<T>({
  columns,
  rows,
  rowKey,
  label,
  actions,
  actionsLabel,
  rowClassName,
  mode = 'auto',
  className = '',
}: ResponsiveTableProps<T>) {
  const desktop = useIsDesktop();
  const asTable = mode === 'table' || (mode === 'auto' && desktop);

  if (asTable) {
    return (
      <div className={`card overflow-x-auto p-0 ${className}`}>
        <table className="w-full text-sm" aria-label={label}>
          <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
            <tr>
              {columns.map((c) => (
                <th key={c.key} className={`${TH} ${c.align === 'right' ? 'text-right' : 'text-left'}`}>
                  {c.header}
                </th>
              ))}
              {actions && (
                <th className={TH}>
                  <span className="sr-only">{actionsLabel}</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={rowKey(r)}
                className={`border-b border-ink-100 last:border-0 dark:border-ink-800 ${rowClassName?.(r) ?? ''}`}
              >
                {columns.map((c) => (
                  <td key={c.key} className={`${TD} ${c.align === 'right' ? 'text-right' : ''} ${c.className ?? ''}`}>
                    {c.cell(r)}
                  </td>
                ))}
                {actions && <td className={`${TD} text-right`}>{actions(r)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  const primary = columns.find((c) => c.primary) ?? columns[0];
  const rest = columns.filter((c) => c !== primary && !c.hideOnCard);
  return (
    <ul aria-label={label} className={`space-y-2.5 ${className}`}>
      {rows.map((r) => (
        <li
          key={rowKey(r)}
          className={`card p-3.5 ${rowClassName?.(r) ?? ''}`}
        >
          {primary && <div className="min-w-0 break-words text-[14px] font-medium">{primary.cell(r)}</div>}
          {rest.length > 0 && (
            <dl className="mt-2 grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-[13px]">
              {rest.map((c) => (
                <div key={c.key} className="contents">
                  <dt className="text-ink-500 dark:text-ink-400">{c.cardLabel ?? c.header}</dt>
                  <dd className="min-w-0 break-words text-right">{c.cell(r)}</dd>
                </div>
              ))}
            </dl>
          )}
          {actions && <div className="mt-3 flex flex-wrap justify-end gap-2 [&_a]:min-h-[44px] [&_button]:min-h-[44px]">{actions(r)}</div>}
        </li>
      ))}
    </ul>
  );
}
