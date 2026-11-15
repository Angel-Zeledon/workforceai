/**
 * Wraps a Plotly chart with a text alternative (WCAG 1.1.1).
 *
 * - `role="figure"` named by the chart title and described by a
 *   screen-reader-only summary computed from the traces.
 * - The SVG itself is hidden from assistive tech (its tick soup is noise).
 * - A "View as table" toggle shows the plotted points as a real table for
 *   everyone (keyboard, screen reader, or anyone who wants exact values).
 *
 * Used by `PlotlyFigure` and by the hand-built `<Plot>` charts.
 */

import { useId, useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Table2 } from 'lucide-react';

import { formatInteger } from '@/i18n/format';
import {
  figureToTable,
  summarizeFigure,
  titleText,
  type ChartTableHeaders,
} from './chartSummary';

export interface ChartTextAlternativeProps extends ChartTableHeaders {
  /** The traces handed to Plotly. */
  data: ReadonlyArray<object> | undefined | null;
  /** The layout handed to Plotly (axis titles feed the summary and table). */
  layout?: object | null;
  /** Accessible name for the chart; falls back to the layout title. */
  title?: string;
  /** Replaces the computed summary when the caller knows better. */
  summary?: string;
  /** Show the "View as table" toggle when the traces are tabular. */
  showTable?: boolean;
  /** Class for the outer wrapper. */
  className?: string;
  children: ReactNode;
}

export function ChartTextAlternative({
  data,
  layout,
  title,
  summary,
  showTable = true,
  labelHeader,
  valueHeader,
  className,
  children,
}: ChartTextAlternativeProps) {
  const { t } = useTranslation('runs');
  const id = useId();
  const [open, setOpen] = useState(false);
  const traces = data as ReadonlyArray<Record<string, unknown>> | undefined | null;
  const lay = layout as Record<string, unknown> | undefined | null;

  const text = useMemo(
    () => summary || summarizeFigure(traces, lay, t, title),
    [summary, traces, lay, t, title],
  );
  const table = useMemo(
    () => (showTable ? figureToTable(traces, lay, t, { labelHeader, valueHeader }) : null),
    [showTable, traces, lay, t, labelHeader, valueHeader],
  );
  const name = title || titleText(lay?.title) || t('plot.untitled');
  const summaryId = `${id}-summary`;
  const tableId = `${id}-table`;

  return (
    <div
      role="figure"
      aria-label={name}
      aria-describedby={summaryId}
      className={className}
      data-testid="chart-text-alternative"
    >
      <div aria-hidden="true">{children}</div>
      <p id={summaryId} className="sr-only">
        {text}
      </p>
      {table && (
        <div className="mt-2">
          <button
            type="button"
            className="inline-flex items-center gap-1.5 rounded px-1.5 py-1 text-xs text-ink-600 hover:text-ink-900 hover:bg-ink-100 dark:text-ink-300 dark:hover:text-ink-50 dark:hover:bg-ink-800"
            aria-expanded={open}
            aria-controls={tableId}
            onClick={() => setOpen((o) => !o)}
          >
            <Table2 className="h-3.5 w-3.5" aria-hidden />
            {open ? t('plot.hideTable') : t('plot.viewTable')}
          </button>
          <div id={tableId} hidden={!open} className="mt-2">
            {open && (
              <>
                <div className="max-h-80 overflow-auto rounded border border-ink-200 dark:border-ink-800">
                  <table className="w-full text-xs">
                    <caption className="sr-only">{t('plot.tableCaption', { title: name })}</caption>
                    <thead className="sticky top-0 bg-ink-50 text-ink-600 dark:bg-ink-900 dark:text-ink-300">
                      <tr>
                        {table.columns.map((c, i) => (
                          <th
                            key={i}
                            scope="col"
                            className={`px-3 py-1.5 font-medium ${i === table.columns.length - 1 ? 'text-right' : 'text-left'}`}
                          >
                            {c}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {table.rows.map((row, r) => (
                        <tr key={r} className="border-t border-ink-100 dark:border-ink-800">
                          {row.map((cell, c) => (
                            <td
                              key={c}
                              className={`px-3 py-1 text-ink-800 dark:text-ink-200 ${c === row.length - 1 ? 'text-right tabular-nums' : ''}`}
                            >
                              {cell}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {table.total > table.rows.length && (
                  <p className="mt-1 text-[11px] text-ink-500 dark:text-ink-400">
                    {t('plot.tableTruncated', {
                      shown: formatInteger(table.rows.length),
                      total: formatInteger(table.total),
                    })}
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
