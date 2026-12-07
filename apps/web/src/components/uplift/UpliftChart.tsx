/** Qini curve: extra good outcomes gained by acting on the top share, against acting at random. */
import { useTranslation } from 'react-i18next';
import { formatNumber } from '@/i18n/format';
import type { UpliftResult } from './upliftTypes';

const W = 640;
const H = 240;
const PAD = { l: 8, r: 8, t: 14, b: 28 };

export function UpliftChart({ curves, coefficient }: { curves: UpliftResult['curves']; coefficient: number }) {
  const { t } = useTranslation('runs');
  const ys = [...curves.qini, ...curves.random, 0];
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const span = hi - lo || 1;
  const x = (v: number) => PAD.l + v * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / span) * (H - PAD.t - PAD.b);
  const path = (vals: number[]) =>
    vals.map((v, i) => `${i ? 'L' : 'M'}${x(curves.fraction[i]).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const peak = curves.qini.reduce((b, v, i) => (v > curves.qini[b] ? i : b), 0);
  return (
    <figure className="m-0">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={t('uplift.chart.title')}
        className="h-auto w-full text-ink-500 dark:text-ink-400"
      >
        <desc>
          {t('uplift.chart.summary', {
            share: formatNumber(curves.fraction[peak] * 100, { maximumFractionDigits: 0 }),
            coefficient: formatNumber(coefficient, { maximumFractionDigits: 3 }),
          })}
        </desc>
        <line x1={PAD.l} x2={W - PAD.r} y1={y(0)} y2={y(0)} stroke="currentColor" strokeWidth="1" opacity="0.5" />
        <path d={path(curves.random)} fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="6 4" />
        <path d={path(curves.qini)} fill="none" strokeWidth="2.25" className="stroke-accent-600 dark:stroke-accent-400" />
        <circle cx={x(curves.fraction[peak])} cy={y(curves.qini[peak])} r="5" strokeWidth="2" className="fill-white stroke-accent-700 dark:fill-ink-900 dark:stroke-accent-300" />
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <text key={v} x={x(v)} y={H - 8} fontSize="10.5" fill="currentColor" textAnchor={v === 0 ? 'start' : v === 1 ? 'end' : 'middle'}>
            {formatNumber(v * 100, { maximumFractionDigits: 0 })}%
          </text>
        ))}
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-x-4 text-xs text-ink-500 dark:text-ink-400">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4 bg-accent-600 dark:bg-accent-400" aria-hidden />
          {t('uplift.chart.model')}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-0 w-4 border-t-2 border-dashed border-current" aria-hidden />
          {t('uplift.chart.random')}
        </span>
        <span>{t('uplift.chart.x')}</span>
      </figcaption>
    </figure>
  );
}
