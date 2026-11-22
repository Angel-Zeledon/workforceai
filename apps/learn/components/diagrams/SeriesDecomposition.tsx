/**
 * A monthly series split into its parts: observed = trend + seasonal + residual.
 * Four stacked panels share the time axis. Deterministic synthetic data
 * (illustrative). Labels are props so a translated lesson can pass its own words.
 */
const W = 480;
const LEFT = 60;
const RIGHT = 468;
const N = 48;
const PANEL_H = 52;
const GAP = 14;
const TOP = 8;

const trend = (t: number) => 100 + 1.2 * t;
const seasonal = (t: number) => 12 * Math.sin((2 * Math.PI * t) / 12);
/** Small repeatable wiggle, no randomness so the build is stable. */
const resid = (t: number) => 3 * Math.sin(t * 2.7) * Math.cos(t * 1.3);
const observed = (t: number) => trend(t) + seasonal(t) + resid(t);

function panel(f: (t: number) => number, lo: number, hi: number, y0: number): string {
  const pts: string[] = [];
  for (let t = 0; t < N; t++) {
    const x = LEFT + (t / (N - 1)) * (RIGHT - LEFT);
    const y = y0 + PANEL_H - ((f(t) - lo) / (hi - lo)) * PANEL_H;
    pts.push(`${t ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`);
  }
  return pts.join(' ');
}

export default function SeriesDecomposition({
  observedLabel = 'Observed',
  trendLabel = 'Trend',
  seasonalLabel = 'Seasonal',
  residualLabel = 'Residual',
  timeLabel = 'Time (months)',
}: {
  observedLabel?: string;
  trendLabel?: string;
  seasonalLabel?: string;
  residualLabel?: string;
  timeLabel?: string;
}) {
  const rows = [
    { label: observedLabel, f: observed, lo: 85, hi: 175, cls: 'stroke-ink-900' },
    { label: trendLabel, f: trend, lo: 85, hi: 175, cls: 'stroke-accent-600' },
    { label: seasonalLabel, f: seasonal, lo: -15, hi: 15, cls: 'stroke-emerald-600' },
    { label: residualLabel, f: resid, lo: -6, hi: 6, cls: 'stroke-amber-500' },
  ];
  const H = TOP + rows.length * (PANEL_H + GAP) + 10;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${observedLabel} = ${trendLabel} + ${seasonalLabel} + ${residualLabel}`}
      className="h-auto w-full"
    >
      {rows.map((r, i) => {
        const y0 = TOP + i * (PANEL_H + GAP);
        return (
          <g key={r.label}>
            <rect x={LEFT} y={y0} width={RIGHT - LEFT} height={PANEL_H} rx={4} className="fill-ink-50 stroke-ink-200" />
            <text x={LEFT - 8} y={y0 + PANEL_H / 2 + 3} textAnchor="end" className="fill-ink-600 text-[10px]">
              {r.label}
            </text>
            <path d={panel(r.f, r.lo, r.hi, y0)} fill="none" strokeWidth={1.8} className={r.cls} />
          </g>
        );
      })}
      <text x={(LEFT + RIGHT) / 2} y={H - 2} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {timeLabel} &#8594;
      </text>
    </svg>
  );
}
