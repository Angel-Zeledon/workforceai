/**
 * Left: a trending series (not stationary). Right: its first differences,
 * which hover around a constant level. Deterministic synthetic data
 * (illustrative). Labels are props.
 */
const W = 480;
const H = 190;
const N = 40;
const PW = 210;
const PH = 110;
const TOP = 28;
const XL = 6;
const XR = 262;

const noise = (t: number) => Math.sin(t * 2.3) * Math.cos(t * 0.9);
/** Linear trend plus a slow wave plus wiggle. */
const series = (t: number) => 50 + 2.4 * t + 3 * Math.sin(t / 3) + 3 * noise(t);
const diffs = (t: number) => series(t + 1) - series(t);

function path(f: (t: number) => number, n: number, lo: number, hi: number, x0: number): string {
  const pts: string[] = [];
  for (let t = 0; t < n; t++) {
    const x = x0 + (t / (n - 1)) * PW;
    const y = TOP + PH - ((f(t) - lo) / (hi - lo)) * PH;
    pts.push(`${t ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`);
  }
  return pts.join(' ');
}

export default function DifferencingEffect({
  beforeLabel = 'Original: the level drifts upward',
  afterLabel = 'After differencing: a steady level',
  timeLabel = 'Time',
  meanLabel = 'Constant mean',
}: {
  beforeLabel?: string;
  afterLabel?: string;
  timeLabel?: string;
  meanLabel?: string;
}) {
  const d = Array.from({ length: N - 1 }, (_, t) => diffs(t));
  const dMean = d.reduce((a, b) => a + b, 0) / d.length;
  const dLo = dMean - 6;
  const dHi = dMean + 6;
  const meanY = TOP + PH - ((dMean - dLo) / (dHi - dLo)) * PH;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${beforeLabel}; ${afterLabel}`} className="h-auto w-full">
      <text x={XL} y={16} className="fill-ink-700 text-[11px] font-medium">
        {beforeLabel}
      </text>
      <rect x={XL} y={TOP} width={PW} height={PH} rx={4} className="fill-ink-50 stroke-ink-200" />
      <path d={path(series, N, 40, 160, XL)} fill="none" strokeWidth={2} className="stroke-ink-900" />
      <text x={XL + PW / 2} y={TOP + PH + 16} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {timeLabel} &#8594;
      </text>

      <text x={XR} y={16} className="fill-ink-700 text-[11px] font-medium">
        {afterLabel}
      </text>
      <rect x={XR} y={TOP} width={PW} height={PH} rx={4} className="fill-ink-50 stroke-ink-200" />
      <line x1={XR} y1={meanY} x2={XR + PW} y2={meanY} strokeDasharray="4 3" className="stroke-ink-400" />
      <path d={path(diffs, N - 1, dLo, dHi, XR)} fill="none" strokeWidth={2} className="stroke-accent-600" />
      <text x={XR + PW - 4} y={meanY - 5} textAnchor="end" className="fill-ink-500 text-[10px]">
        {meanLabel}
      </text>
      <text x={XR + PW / 2} y={TOP + PH + 16} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {timeLabel} &#8594;
      </text>
    </svg>
  );
}
