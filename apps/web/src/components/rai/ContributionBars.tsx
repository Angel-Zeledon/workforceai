/**
 * Why one row got its answer: one horizontal bar per input, pushing the answer
 * up (right, accent) or down (left, grey) from the average. Shared by the
 * model's Responsible AI tab, the what-if panel and the deployment tester.
 */
import { useTranslation } from 'react-i18next';
import type { ExplanationItem } from '@/api/rai';
import { formatNumber } from '@/i18n/format';

const OTHER = '(other)';

function num(v: number): string {
  return formatNumber(v, { maximumSignificantDigits: 3 });
}

function shown(v: unknown): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number') return num(v);
  return String(v);
}

export function ContributionBars({
  item,
  probability = false,
  limit = 12,
}: {
  item: ExplanationItem;
  /** The answer is a probability (0 to 1) rather than a value. */
  probability?: boolean;
  /** How many inputs to draw (the rest stay in "other inputs"). */
  limit?: number;
}) {
  const { t } = useTranslation('rai');
  const fmt = (v: number) => (probability ? formatNumber(v, { style: 'percent', maximumFractionDigits: 1 }) : num(v));
  const signed = (v: number) =>
    probability
      ? formatNumber(v, { style: 'percent', maximumFractionDigits: 1, signDisplay: 'exceptZero' })
      : formatNumber(v, { maximumSignificantDigits: 3, signDisplay: 'exceptZero' });
  const rows = item.contributions.filter((c) => c.feature !== OTHER).slice(0, limit);
  const other = item.contributions.find((c) => c.feature === OTHER);
  const all = other ? [...rows, other] : rows;
  const max = Math.max(...all.map((c) => Math.abs(c.contribution)), 1e-12);
  return (
    <figure className="m-0" data-testid="contribution-bars">
      <figcaption className="mb-2 text-[12.5px] text-ink-600 dark:text-ink-300">
        {t('explain.baseToValue', { base: fmt(item.base_value), value: fmt(item.value) })}
        <span className="ml-2 text-[11.5px] text-ink-500 dark:text-ink-400">
          {item.exact ? t('explain.exact') : t('explain.estimated', { method: item.method })}
        </span>
      </figcaption>
      <ul className="space-y-1.5" aria-label={t('explain.listAria')}>
        {all.map((c) => {
          const up = c.contribution >= 0;
          const w = Math.max(2, Math.round((Math.abs(c.contribution) / max) * 50));
          const isOther = c.feature === OTHER;
          return (
            <li key={c.feature} className="text-[12.5px]" data-testid="contribution-row">
              <div className="flex items-baseline justify-between gap-2">
                <span className="min-w-0 truncate text-ink-800 dark:text-ink-100">
                  {isOther ? (
                    <span className="font-medium">{t('explain.other', { count: c.features?.length ?? 0 })}</span>
                  ) : (
                    <>
                      <span className="font-medium">{c.feature}</span>
                      {shown(c.value) !== '' && (
                        <>
                          {' = '}
                          <span className="font-mono">{shown(c.value)}</span>
                        </>
                      )}
                    </>
                  )}
                </span>
                <span className="shrink-0 font-mono tabular-nums text-ink-600 dark:text-ink-300">
                  {signed(c.contribution)}
                </span>
              </div>
              <div
                className="relative mt-0.5 h-2 rounded-full bg-ink-100 dark:bg-ink-800"
                role="img"
                aria-label={t(up ? 'explain.pushesUp' : 'explain.pushesDown', { feature: isOther ? t('explain.otherShort') : c.feature })}
              >
                <span className="absolute left-1/2 top-0 h-full w-px bg-ink-300 dark:bg-ink-600" aria-hidden />
                <span
                  className={`absolute top-0 h-full rounded-full ${up ? 'bg-accent-600' : 'bg-ink-400 dark:bg-ink-500'}`}
                  style={up ? { left: '50%', width: `${w}%` } : { right: '50%', width: `${w}%` }}
                />
              </div>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 flex justify-between text-[11px] text-ink-500 dark:text-ink-400" aria-hidden>
        <span>{t('explain.axisDown')}</span>
        <span>{t('explain.axisUp')}</span>
      </p>
    </figure>
  );
}
