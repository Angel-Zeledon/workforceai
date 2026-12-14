/** Drill-through: the source rows behind a panel (filters and the clicked mark applied), with a CSV download. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsDepthApi, saveBlob } from '@/api/dashboardsDepth';
import type { RenderFilters } from '@/api/dashboardTypes';
import { Dialog } from '@/components/Dialog';
import { rowsToCsv } from '@/components/dashboards/depth.helpers';
import { formatValue } from '@/components/dashboards/dashboards.helpers';
import { WithHelp } from '@/components/ui/HelpTip';

export interface DrillTarget {
  panelId: string;
  title: string;
  column: string;
  value: string;
}

export function DrillRowsDialog({
  dashboardId,
  target,
  filters,
  locale,
  onClose,
}: {
  dashboardId: string;
  target: DrillTarget | null;
  filters: RenderFilters;
  locale: string;
  onClose: () => void;
}) {
  const { t } = useTranslation('dashboardsDepth');
  const { t: tc } = useTranslation('common');
  const rows = useQuery({
    queryKey: ['dashboard-panel-rows', dashboardId, target?.panelId, target?.column, target?.value, filters],
    queryFn: () =>
      dashboardsDepthApi.rows(dashboardId, target!.panelId, { filters, select: { [target!.column]: [target!.value] }, limit: 100 }),
    enabled: !!target,
  });
  const data = rows.data;
  return (
    <Dialog
      open={target !== null}
      onClose={onClose}
      size="xl"
      title={t('rows.title', { title: target?.title ?? '', column: target?.column ?? '', value: target?.value ?? '' })}
      footer={
        <div className="flex w-full items-center justify-between gap-2">
          <span className="text-xs text-ink-500">
            {data ? (data.truncated ? t('rows.truncated', { shown: data.rows.length, total: data.matched_rows }) : t('rows.count', { count: data.rows.length })) : ''}
          </span>
          <div className="flex gap-2">
            <span className="inline-flex items-center gap-1">
              <button
                type="button"
                className="btn-secondary"
                disabled={!data || data.rows.length === 0}
                onClick={() => data && saveBlob(new Blob([rowsToCsv(data.columns, data.rows)], { type: 'text/csv;charset=utf-8' }), `${target?.panelId ?? 'rows'}.csv`)}
              >
                {t('rows.csv')}
              </button>
              <WithHelp id="bidash.rowsCsv">
                <span className="sr-only">{t('rows.csv')}</span>
              </WithHelp>
            </span>
            <button type="button" className="btn-secondary" onClick={onClose}>
              {tc('actions.close')}
            </button>
          </div>
        </div>
      }
    >
      {rows.isLoading ? <p className="text-sm text-ink-500">{tc('states.loading')}</p> : null}
      {rows.isError ? (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(rows.error)}
        </p>
      ) : null}
      {data && data.rows.length === 0 ? <p className="text-sm text-ink-500">{t('rows.none')}</p> : null}
      {data && data.rows.length > 0 ? (
        <div className="max-h-[60vh] overflow-auto" tabIndex={0} role="region" aria-label={t('rows.tableAria')}>
          <table className="w-full text-sm">
            <thead>
              <tr>
                {data.columns.map((c) => (
                  <th key={c} scope="col" className="sticky top-0 whitespace-nowrap border-b border-ink-200 bg-white px-2 py-1 text-left font-medium text-ink-500 dark:border-ink-700 dark:bg-ink-900">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r, i) => (
                <tr key={i}>
                  {r.map((v, k) => (
                    <td key={k} className={`whitespace-nowrap border-b border-ink-100 px-2 py-1 dark:border-ink-800 ${data.kinds[data.columns[k] ?? ''] === 'numeric' ? 'text-right tabular-nums' : ''}`}>
                      {typeof v === 'number' ? formatValue(v, null, null, locale) : String(v ?? '-')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Dialog>
  );
}
