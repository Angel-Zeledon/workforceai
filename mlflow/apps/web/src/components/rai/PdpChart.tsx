/**
 * Partial dependence (bold) over faint individual lines (ICE) for one input.
 * Numbers draw lines; categories draw points at each level.
 */
import { useTranslation } from 'react-i18next';
import type { PdpResult } from '@/api/rai';
import { formatNumber } from '@/i18n/format';

const W = 560;
const H = 240;
const PAD = { l: 48, r: 12, t: 12, b: 32 };

export function PdpChart({ data, probability }: { data: PdpResult; probability: boolean }) {
  const { t } = useTranslation('rai');
  const numeric = data.kind === 'number' && data.grid.every((g) => typeof g === 'number');
  const lines = data.ice;
  const vals = [...data.pdp, ...lines.flat()].filter((v): v is number => typeof v === 'number');
  if (vals.length === 0 || data.grid.length === 0) return null;
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (probability && !data.centered) {
    lo = Math.min(lo, 0);
    hi = Math.max(hi, 1);
  }
  if (data.centered) {
    lo = Math.min(lo, 0);
    hi = Math.max(hi, 0);
  }
  if (hi === lo) hi = lo + 1;
  const n = data.grid.length;
  const xs = numeric ? data.grid.map((g) => Number(g)) : data.grid.map((_, i) => i);
  const xLo = Math.min(...xs);
  const xHi = Math.max(...xs);
  const px = (v: number) => PAD.l + (xHi === xLo ? 0.5 : (v - xLo) / (xHi - xLo)) * (W - PAD.l - PAD.r);
  const py = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
  const fmt = (v: number) =>
    probability && !data.centered
      ? formatNumber(v, { style: 'percent', maximumFractionDigits: 0 })
      : formatNumber(v, { maximumSignificantDigits: 3 });
  const path = (ys: Array<number | null>) => {
    let d = '';
    let pen = false;
    ys.forEach((y, i) => {
      if (typeof y !== 'number') {
        pen = false;
        return;
      }
      d += `${pen ? 'L' : 'M'}${px(xs[i]!).toFixed(1)},${py(y).toFixed(1)} `;
      pen = true;
    });
    return d;
  };
  const first = data.pdp.find((v): v is number => typeof v === 'number');
  const last = [...data.pdp].reverse().find((v): v is number => typeof v === 'number');
  return (
    <figure className="m-0" data-testid="pdp-chart">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={t('pdp.chartAria', { feature: data.feature, from: fmt(first ?? 0), to: fmt(last ?? 0) })}
        className="h-auto w-full text-ink-500 dark:text-ink-400"
      >
        {[0, 0.5, 1].map((f) => {
          const v = lo + f * (hi - lo);
          return (
            <g key={f}>
              <line x1={PAD.l} x2={W - PAD.r} y1={py(v)} y2={py(v)} stroke="currentColor" opacity="0.18" />
              <text x={PAD.l - 6} y={py(v) + 3.5} textAnchor="end" fontSize="10.5" fill="currentColor">
                {fmt(v)}
              </text>
            </g>
          );
        })}
        {data.centered && <line x1={PAD.l} x2={W - PAD.r} y1={py(0)} y2={py(0)} stroke="currentColor" opacity="0.5" strokeDasharray="3 3" />}
        {numeric
          ? lines.map((ys, i) => <path key={i} d={path(ys)} fill="none" strokeWidth="1" className="stroke-ink-400 dark:stroke-ink-500" opacity="0.35" />)
          : lines.map((ys, i) =>
              ys.map((y, j) =>
                typeof y === 'number' ? <circle key={`${i}-${j}`} cx={px(xs[j]!)} cy={py(y)} r="1.8" className="fill-ink-400 dark:fill-ink-500" opacity="0.4" /> : null,
              ),
            )}
        {numeric ? (
          <path d={path(data.pdp)} fill="none" strokeWidth="3" strokeLinejoin="round" className="stroke-accent-600 dark:stroke-accent-400" />
        ) : (
          data.pdp.map((y, i) =>
            typeof y === 'number' ? <circle key={i} cx={px(xs[i]!)} cy={py(y)} r="5.5" className="fill-accent-600 stroke-white dark:fill-accent-400 dark:stroke-ink-900" strokeWidth="1.5" /> : null,
          )
        )}
        {numeric ? (
          [xLo, (xLo + xHi) / 2, xHi].map((v, i) => (
            <text key={i} x={px(v)} y={H - 10} textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'} fontSize="10.5" fill="currentColor">
              {formatNumber(v, { maximumSignificantDigits: 3 })}
            </text>
          ))
        ) : (
          data.grid.slice(0, n).map((g, i) => (
            <text key={i} x={px(xs[i]!)} y={H - 10} textAnchor="middle" fontSize="10.5" fill="currentColor">
              {String(g).slice(0, 10)}
            </text>
          ))
        )}
      </svg>
      <figcaption className="mt-1 flex flex-wrap justify-center gap-x-4 text-[11.5px] text-ink-500 dark:text-ink-400">
        <span>{data.centered ? t('pdp.axisChange') : probability ? t('pdp.axisProbability', { class: data.class ?? '' }) : t('pdp.axisValue')}</span>
        <span>{t('pdp.legend', { rows: data.ice_rows })}</span>
      </figcaption>
    </figure>
  );
}
