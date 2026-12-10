/** Error rate over one or two inputs: darker cells fail more. Scrolls sideways on narrow screens. */
import { useTranslation } from 'react-i18next';
import type { ErrorHeatmap as Heat } from '@/api/rai';
import { formatNumber, formatPercent } from '@/i18n/format';

export function ErrorHeatmap({ heat }: { heat: Heat }) {
  const { t } = useTranslation('rai');
  const cell = new Map(heat.cells.map((c) => [`${c.x}:${c.y}`, c]));
  const max = Math.max(0.0001, ...heat.cells.map((c) => c.error_rate ?? 0));
  return (
    <div className="overflow-x-auto" data-testid="error-heatmap">
      <table className="min-w-[24rem] border-separate border-spacing-0.5 text-[12px]">
        <caption className="mb-1 text-left text-[12px] text-ink-600 dark:text-ink-300">
          {heat.y ? t('errors.heatCaption2', { x: heat.x, y: heat.y }) : t('errors.heatCaption1', { x: heat.x })}
        </caption>
        <thead>
          <tr>
            <th className="p-1" scope="col">
              <span className="sr-only">{heat.y ?? heat.x}</span>
            </th>
            {heat.x_bins.map((b) => (
              <th key={b} scope="col" className="max-w-[7rem] truncate p-1 text-center font-medium text-ink-600 dark:text-ink-300" title={b}>
                {b}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {heat.y_bins.map((yb, yi) => (
            <tr key={yb}>
              <th scope="row" className="max-w-[7rem] truncate p-1 text-right font-medium text-ink-600 dark:text-ink-300" title={yb}>
                {heat.y ? yb : ''}
              </th>
              {heat.x_bins.map((xb, xi) => {
                const c = cell.get(`${xi}:${yi}`);
                const rate = c?.error_rate;
                const alpha = typeof rate === 'number' ? Math.min(0.9, 0.12 + (rate / max) * 0.78) : 0;
                return (
                  <td
                    key={xb}
                    className="rounded p-1.5 text-center font-mono tabular-nums text-ink-900 dark:text-ink-50"
                    style={{ background: typeof rate === 'number' ? `rgba(244, 63, 94, ${alpha})` : undefined }}
                    title={typeof rate === 'number' ? t('errors.cellTitle', { rate: formatPercent(rate, 1), n: formatNumber(c?.n ?? 0) }) : undefined}
                  >
                    {typeof rate === 'number' ? formatPercent(rate, 0) : '-'}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
