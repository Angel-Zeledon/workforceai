/** One feature against the prediction, everything else fixed (an ICE line). */
import { useTranslation } from 'react-i18next';
import type { Scalar, WhatIfSensitivity } from '@/api/whatif';
import { formatNumber } from '@/i18n/format';
import { show } from './whatifLogic';

const W = 560;
const H = 220;
const PAD = { l: 44, r: 12, t: 12, b: 30 };

export function SensitivityChart({
  data,
  probability,
}: {
  data: WhatIfSensitivity;
  /** Scores are probabilities (0 to 1) rather than values. */
  probability: boolean;
}) {
  const { t } = useTranslation('runs');
  const pts = data.points.filter((p) => p.score !== null) as Array<{ x: Scalar; score: number; prediction: Scalar }>;
  if (pts.length === 0) return null;
  const numeric = data.kind === 'number';
  const scores = pts.map((p) => p.score);
  const lo = probability ? 0 : Math.min(...scores);
  const hi = probability ? 1 : Math.max(...scores);
  const span = hi - lo || 1;
  const xs = numeric ? pts.map((p) => Number(p.x)) : pts.map((_, i) => i);
  const xLo = Math.min(...xs);
  const xHi = Math.max(...xs);
  const px = (v: number) => PAD.l + (xHi === xLo ? 0.5 : (v - xLo) / (xHi - xLo)) * (W - PAD.l - PAD.r);
  const py = (v: number) => PAD.t + (1 - (v - lo) / span) * (H - PAD.t - PAD.b);
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${px(xs[i]).toFixed(1)},${py(p.score).toFixed(1)}`).join(' ');
  const cur = pts.findIndex((p) => p.x === data.current);
  const fmt = (v: number) => (probability ? formatNumber(v, { style: 'percent', maximumFractionDigits: 0 }) : formatNumber(v, { maximumSignificantDigits: 3 }));
  const summary = t('whatif.chart.summary', {
    feature: data.feature,
    from: fmt(scores[0]),
    to: fmt(scores[scores.length - 1]),
  });
  return (
    <figure className="m-0">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t('whatif.chart.title', { feature: data.feature })} className="h-auto w-full text-ink-500 dark:text-ink-400">
        <desc>{summary}</desc>
        {[0, 0.5, 1].map((f) => {
          const v = lo + f * span;
          return (
            <g key={f}>
              <line x1={PAD.l} x2={W - PAD.r} y1={py(v)} y2={py(v)} stroke="currentColor" opacity="0.18" />
              <text x={PAD.l - 6} y={py(v) + 3.5} textAnchor="end" fontSize="10.5" fill="currentColor">
                {fmt(v)}
              </text>
            </g>
          );
        })}
        {numeric ? (
          <path d={path} fill="none" strokeWidth="2.25" className="stroke-accent-600 dark:stroke-accent-400" />
        ) : (
          pts.map((p, i) => (
            <rect key={String(p.x)} x={px(xs[i]) - 9} y={py(p.score)} width="18" height={Math.max(py(lo) - py(p.score), 1)} rx="3" className="fill-accent-500/70 dark:fill-accent-400/70" />
          ))
        )}
        {cur >= 0 && (
          <circle cx={px(xs[cur])} cy={py(pts[cur].score)} r="5.5" strokeWidth="2" className="fill-white stroke-accent-700 dark:fill-ink-900 dark:stroke-accent-300" />
        )}
        {numeric ? (
          [xLo, (xLo + xHi) / 2, xHi].map((v, i) => (
            <text key={i} x={px(v)} y={H - 10} textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'} fontSize="10.5" fill="currentColor">
              {show(Number(v.toPrecision(3)))}
            </text>
          ))
        ) : (
          pts.map((p, i) => (
            <text key={String(p.x)} x={px(xs[i])} y={H - 10} textAnchor="middle" fontSize="10.5" fill="currentColor">
              {show(p.x).slice(0, 10)}
            </text>
          ))
        )}
      </svg>
      <figcaption className="mt-1 text-center text-[11.5px] text-ink-500 dark:text-ink-400">
        {probability ? t('whatif.chart.axisProbability', { class: data.class ?? '' }) : t('whatif.chart.axisValue')}
      </figcaption>
    </figure>
  );
}
