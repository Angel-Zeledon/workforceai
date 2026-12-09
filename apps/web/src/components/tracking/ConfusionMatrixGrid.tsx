/**
 * Confusion matrix as a heat grid: rows are the true class, columns the
 * predicted one, and the colour of a cell is its share of the row (so a rare
 * class stays readable). Shared by the artifact preview and the compare page.
 */
import { useTranslation } from 'react-i18next';
import { formatInteger, formatPercent } from '@/i18n/format';

export interface ConfusionMatrixGridProps {
  labels: readonly string[];
  matrix: readonly (readonly number[])[];
  /** Show each cell as the share of its row instead of the count. */
  percent?: boolean;
  /** Caption above the grid. */
  title?: string;
  className?: string;
}

export function ConfusionMatrixGrid({ labels, matrix, percent = false, title, className = '' }: ConfusionMatrixGridProps) {
  const { t } = useTranslation('tracking');
  const rowSum = matrix.map((r) => r.reduce((a, b) => a + (Number.isFinite(b) ? b : 0), 0));
  const name = (i: number) => labels[i] ?? String(i);
  return (
    <figure className={`m-0 ${className}`}>
      {title && <figcaption className="mb-1 text-sm font-medium">{title}</figcaption>}
      <div className="overflow-x-auto">
        <table className="border-separate border-spacing-0.5 text-xs" aria-label={title ?? t('confusion.aria')}>
          <thead>
            <tr>
              <th className="px-2 py-1 text-left font-normal text-ink-500" scope="col">
                <span className="block">{t('confusion.actual')}</span>
                <span className="block">{t('confusion.predicted')}</span>
              </th>
              {matrix[0]?.map((_, j) => (
                <th key={j} scope="col" className="max-w-[6rem] truncate px-2 py-1 font-medium" title={name(j)}>
                  {name(j)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.map((row, i) => (
              <tr key={i}>
                <th scope="row" className="max-w-[6rem] truncate px-2 py-1 text-left font-medium" title={name(i)}>
                  {name(i)}
                </th>
                {row.map((v, j) => {
                  const frac = rowSum[i]! > 0 ? v / rowSum[i]! : 0;
                  const alpha = 0.06 + 0.9 * frac;
                  return (
                    <td
                      key={j}
                      data-testid="cm-cell"
                      className="min-w-[2.75rem] rounded px-2 py-1.5 text-center tabular-nums"
                      style={{
                        background: `rgba(37, 99, 235, ${alpha.toFixed(3)})`,
                        color: alpha > 0.5 ? '#ffffff' : undefined,
                      }}
                      title={`${name(i)} / ${name(j)}: ${formatInteger(v)} (${formatPercent(frac, 1)})`}
                    >
                      {percent ? formatPercent(frac, 0) : formatInteger(v)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
