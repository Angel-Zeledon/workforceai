/**
 * Monthly net value against the decision threshold (or against the share of cases acted on),
 * with the references, the best point and the point picked with the what-if slider.
 */
import { useTranslation } from 'react-i18next';
import { formatNumber, formatPercent } from '@/i18n/format';
import { mergeLabels, type ClassificationImpact, type ThresholdPoint } from './impactMath';

const W = 640;
const H = 260;
const PAD = { l: 8, r: 8, t: 14, b: 30 };

export interface ImpactChartProps {
  impact: ClassificationImpact;
  money: (v: number) => string;
  /** `threshold` (default): x is the probability cut. `top`: x is the share of cases acted on. */
  mode?: 'threshold' | 'top';
  /** The point picked with the what-if slider (the best one when absent). */
  selected?: ThresholdPoint;
  /** Cases per month that can be acted on; drawn as a vertical line in `top` mode. */
  capacity?: number;
}

export function ImpactChart({ impact, money, mode = 'threshold', selected, capacity }: ImpactChartProps) {
  const { t } = useTranslation('runs');
  const top = mode === 'top';
  const series = top ? [...impact.allPoints].sort((a, b) => a.share - b.share) : impact.points;
  const ys = [...series.map((p) => p.net), impact.nothing, impact.everyone, ...(impact.baseline === null ? [] : [impact.baseline])];
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const span = hi - lo || 1;
  const xv = (p: ThresholdPoint) => (top ? p.share : Math.min(p.threshold, 1));
  const x = (v: number) => PAD.l + v * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / span) * (H - PAD.t - PAD.b);
  const path = series.map((p, i) => `${i ? 'L' : 'M'}${x(xv(p)).toFixed(1)},${y(p.net).toFixed(1)}`).join(' ');
  const refs: Array<{ key: string; v: number; label: string; dash: string }> = [
    { key: 'nothing', v: impact.nothing, label: t('impact.chart.nothing'), dash: '2 4' },
    { key: 'everyone', v: impact.everyone, label: t('impact.chart.everyone'), dash: '6 4' },
    ...(impact.baseline === null ? [] : [{ key: 'baseline', v: impact.baseline, label: t('impact.chart.baseline'), dash: '10 3 2 3' }]),
  ];
  // Lines that sit on top of each other share one label, so the words never overlap.
  const labels = mergeLabels(refs.map((r) => ({ y: y(r.v), label: r.label })));
  const b = impact.best;
  const pick = selected && selected.threshold !== b.threshold ? selected : null;
  const fmtTh = (v: number) => formatNumber(v, { maximumFractionDigits: 2 });
  const desc = t('impact.chart.summary', {
    best: fmtTh(b.threshold),
    value: money(b.net),
    nothing: money(impact.nothing),
    everyone: money(impact.everyone),
  });
  const capShare = top && capacity && capacity > 0 && impact.cases > 0 ? Math.min(1, capacity / impact.cases) : null;
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  return (
    <figure className="m-0">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={t(top ? 'impact.chart.titleTop' : 'impact.chart.title')}
        className="h-auto w-full text-ink-500 dark:text-ink-400"
      >
        <desc>{desc}</desc>
        {refs.map((r) => (
          <line key={r.key} x1={PAD.l} x2={W - PAD.r} y1={y(r.v)} y2={y(r.v)} stroke="currentColor" strokeWidth="1.25" strokeDasharray={r.dash} opacity="0.8" />
        ))}
        {labels.map((l) => (
          <text key={l.label} x={W - PAD.r} y={l.y - 3} textAnchor="end" fontSize="10.5" fill="currentColor">
            {l.label}
          </text>
        ))}
        {capShare !== null ? (
          <g>
            <line x1={x(capShare)} x2={x(capShare)} y1={PAD.t} y2={H - PAD.b} stroke="currentColor" strokeWidth="1.25" strokeDasharray="3 3" />
            <text x={Math.min(x(capShare) + 4, W - 80)} y={PAD.t + 9} fontSize="10.5" fill="currentColor">
              {t('impact.chart.capacity')}
            </text>
          </g>
        ) : null}
        <path d={path} fill="none" strokeWidth="2.25" className="stroke-accent-600 dark:stroke-accent-400" />
        <circle cx={x(xv(b))} cy={y(b.net)} r="5.5" strokeWidth="2" className="fill-white stroke-accent-700 dark:fill-ink-900 dark:stroke-accent-300" />
        <text x={Math.min(Math.max(x(xv(b)), 70), W - 70)} y={Math.max(y(b.net) - 10, 11)} textAnchor="middle" fontSize="11" fontWeight="600" className="fill-ink-900 dark:fill-ink-50">
          {t('impact.chart.best', { threshold: fmtTh(b.threshold) })}
        </text>
        {pick ? (
          <circle cx={x(xv(pick))} cy={y(pick.net)} r="5" strokeWidth="2" className="fill-accent-600 stroke-white dark:fill-accent-400 dark:stroke-ink-900" data-testid="chart-selected" />
        ) : null}
        {ticks.map((tick) => (
          <text key={tick} x={x(tick)} y={H - 10} textAnchor={tick === 0 ? 'start' : tick === 1 ? 'end' : 'middle'} fontSize="10.5" fill="currentColor">
            {top ? formatPercent(tick) : formatNumber(tick, { maximumFractionDigits: 2 })}
          </text>
        ))}
      </svg>
      <figcaption className="mt-1 text-center text-[11.5px] text-ink-500 dark:text-ink-400">
        {t(top ? 'impact.chart.axisTop' : 'impact.chart.axis')}
      </figcaption>
    </figure>
  );
}
