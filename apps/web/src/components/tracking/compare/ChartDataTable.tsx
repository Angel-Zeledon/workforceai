/** "View as table" for the hand-drawn compare charts: the same numbers as text (WCAG 1.1.1). */
import { useId, useState } from 'react';
import { Table2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';

export interface ChartDataTableProps {
  caption: string;
  columns: readonly string[];
  rows: readonly (readonly (string | number)[])[];
}

export function ChartDataTable({ caption, columns, rows }: ChartDataTableProps) {
  const { t } = useTranslation('reports');
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-1">
      <button
        type="button"
        className="inline-flex items-center gap-1.5 rounded px-1.5 py-1 text-xs text-ink-600 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-300 dark:hover:bg-ink-800 dark:hover:text-ink-50"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
      >
        <Table2 className="h-3.5 w-3.5" aria-hidden />
        {open ? t('chart.hideTable') : t('chart.viewTable')}
      </button>
      <div id={id} hidden={!open} className="mt-1">
        {open && (
          <div className="max-h-72 overflow-auto rounded border border-ink-200 dark:border-ink-800">
            <table className="w-full text-xs">
              <caption className="sr-only">{caption}</caption>
              <thead className="sticky top-0 bg-ink-50 text-ink-600 dark:bg-ink-900 dark:text-ink-300">
                <tr>
                  {columns.map((c, i) => (
                    <th key={i} scope="col" className="px-3 py-1.5 text-left font-medium">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, r) => (
                  <tr key={r} className="border-t border-ink-100 dark:border-ink-800">
                    {row.map((cell, c) => (
                      <td key={c} className="px-3 py-1 text-ink-800 dark:text-ink-200">
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
