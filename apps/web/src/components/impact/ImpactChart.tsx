/** Monthly net value against the decision threshold, with the references and the best point. */
import { useTranslation } from 'react-i18next';
import { formatNumber } from '@/i18n/format';
import { mergeLabels, type ClassificationImpact } from './impactMath';

const W = 640;
const H = 260;
const PAD = { l: 8, r: 8, t: 14, b: 30 };

export function ImpactChart({ impact, money }: { impact: ClassificationImpact; money: (v: number) => string }) {
  const { t } = useTranslation('runs');
  const ys = [...impact.points.map((p) => p.net), impact.nothing, impact.everyone, ...(impact.baseline === null ? [] : [impact.baseline])];
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const span = hi - lo || 1;
  const x = (th: number) => PAD.l + th * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / span) * (H - PAD.t - PAD.b);
  const path = impact.points.map((p, i) => `${i ? 'L' : 'M'}${x(p.threshold).toFixed(1)},${y(p.net).toFixed(1)}`).join(' ');
  const refs: Array<{ key: string; v: number; label: string; dash: string }> = [
    { key: 'nothing', v: impact.nothing, label: t('impact.chart.nothing'), dash: '2 4' },
    { key: 'everyone', v: impact.everyone, label: t('impact.chart.everyone'), dash: '6 4' },
    ...(impact.baseline === null ? [] : [{ key: 'baseline', v: impact.baseline, label: t('impact.chart.baseline'), dash: '10 3 2 3' }]),
  ];
  // Lines that sit on top of each other share one label, so the words never overlap.
  const labels = mergeLabels(refs.map((r) => ({ y: y(r.v), label: r.label })));
  const b = impact.best;
  const desc = t('impact.chart.summary', {
    best: formatNumber(b.threshold, { maximumFractionDigits: 2 }),
    value: money(b.net),
    nothing: money(impact.nothing),
    everyone: money(impact.everyone),
  });
  return (
    <figure className="m-0">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={t('impact.chart.title')}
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
        <path d={path} fill="none" strokeWidth="2.25" className="stroke-accent-600 dark:stroke-accent-400" />
        <circle cx={x(b.threshold)} cy={y(b.net)} r="5.5" strokeWidth="2" className="fill-white stroke-accent-700 dark:fill-ink-900 dark:stroke-accent-300" />
        <text x={Math.min(Math.max(x(b.threshold), 70), W - 70)} y={Math.max(y(b.net) - 10, 11)} textAnchor="middle" fontSize="11" fontWeight="600" className="fill-ink-900 dark:fill-ink-50">
          {t('impact.chart.best', { threshold: formatNumber(b.threshold, { maximumFractionDigits: 2 }) })}
        </text>
        {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
          <text key={tick} x={x(tick)} y={H - 10} textAnchor={tick === 0 ? 'start' : tick === 1 ? 'end' : 'middle'} fontSize="10.5" fill="currentColor">
            {formatNumber(tick, { maximumFractionDigits: 2 })}
          </text>
        ))}
      </svg>
      <figcaption className="mt-1 text-center text-[11.5px] text-ink-500 dark:text-ink-400">{t('impact.chart.axis')}</figcaption>
    </figure>
  );
}
