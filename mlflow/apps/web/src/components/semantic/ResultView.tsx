/** A semantic query result: a chart when its shape allows one (one date -> line, one category -> bar), then the table. */
import { useTranslation } from 'react-i18next';
import type { SemanticResult } from '@/api/semantic';
import { PivotChart } from '@/components/explore/PivotChart';
import { semanticChart } from '@/components/explore/pivotChart';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDecimal } from '@/i18n/format';

// eslint-disable-next-line react-refresh/only-export-components
export function formatCell(v: string | number | null, col: SemanticResult['columns'][number]): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'number') {
    const d = col.decimals ?? (col.unit === 'percent' ? 1 : Number.isInteger(v) ? 0 : 2);
    const shown = col.unit === 'percent' ? v * 100 : v;
    const s = formatDecimal(shown, d);
    return col.unit === 'percent' ? `${s}%` : col.currency ? `${s} ${col.currency}` : s;
  }
  return v;
}

export function ResultView({ res }: { res: SemanticResult }) {
  const { t } = useTranslation('settings');
  const chart = semanticChart(res);
  return (
    <div className="space-y-2">
      {chart ? (
        <div className="space-y-1" data-testid="semantic-chart">
          <p className="flex items-center gap-1 text-[13px] font-medium">
            {t('semantic.chart')}
            <HelpTip id="bisem.previewChart" />
          </p>
          <PivotChart data={chart.data} type={chart.type} title={t('semantic.chart')} />
        </div>
      ) : (
        <p className="text-[12px] text-ink-500 dark:text-ink-400" data-testid="semantic-no-chart">
          {t('semantic.noChart')}
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr>
              {res.columns.map((c) => (
                <th key={c.key} className="px-2 py-1 font-medium">
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {res.rows.map((r, i) => (
              <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
                {r.map((v, j) => (
                  <td key={j} className={`px-2 py-1 ${typeof v === 'number' ? 'tabular-nums' : ''}`}>
                    {formatCell(v, res.columns[j]!)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[12px] text-ink-500 dark:text-ink-400">
        {t('semantic.rowCount', { count: res.row_count })}
        {res.truncated ? ` — ${t('semantic.truncated')}` : ''}
        {res.explain.metrics.length ? ` — ${t('semantic.usedMetrics', { list: res.explain.metrics.map((m) => `${m.name} v${m.version}`).join(', ') })}` : ''}
      </p>
    </div>
  );
}
