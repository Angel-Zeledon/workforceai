/**
 * Error against model complexity: bias falls, variance rises, error on new
 * data is U-shaped and training error keeps falling. Used by the overfitting
 * lesson. Labels are props so a translated lesson can pass its own words.
 */
const W = 480;
const H = 280;
const X0 = 52;
const X1 = 456;
const Y0 = 24;
const Y1 = 226;
const VMAX = 1.05;

const bias = (c: number) => 0.9 * (1 - c) ** 2 + 0.03;
const variance = (c: number) => 0.75 * c ** 2 + 0.02;
const total = (c: number) => bias(c) + variance(c) + 0.05;
const train = (c: number) => 0.85 * (1 - c) ** 1.6 + 0.02;

const px = (c: number) => X0 + c * (X1 - X0);
const py = (v: number) => Y1 - (Math.min(v, VMAX) / VMAX) * (Y1 - Y0);

function path(f: (c: number) => number): string {
  const pts: string[] = [];
  for (let i = 0; i <= 60; i++) {
    const c = i / 60;
    pts.push(`${i ? 'L' : 'M'}${px(c).toFixed(1)},${py(f(c)).toFixed(1)}`);
  }
  return pts.join(' ');
}

/** Minimum of total(c): d/dc = -1.8(1-c) + 1.5c = 0. */
const BEST = 1.8 / 3.3;

export default function BiasVarianceCurve({
  xLabel = 'Model complexity',
  yLabel = 'Error',
  biasLabel = 'Bias squared',
  varianceLabel = 'Variance',
  testLabel = 'Error on new data',
  trainLabel = 'Error on training data',
  underLabel = 'Underfitting',
  overLabel = 'Overfitting',
  bestLabel = 'Sweet spot',
}: {
  xLabel?: string;
  yLabel?: string;
  biasLabel?: string;
  varianceLabel?: string;
  testLabel?: string;
  trainLabel?: string;
  underLabel?: string;
  overLabel?: string;
  bestLabel?: string;
}) {
  const midY = (Y0 + Y1) / 2;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${testLabel}, ${trainLabel}, ${biasLabel}, ${varianceLabel}`}
      className="h-auto w-full"
    >
      <rect x={X0} y={Y0} width={px(BEST) - X0} height={Y1 - Y0} className="fill-accent-50" />
      <line x1={X0} y1={Y1} x2={X1} y2={Y1} className="stroke-ink-300" />
      <line x1={X0} y1={Y0} x2={X0} y2={Y1} className="stroke-ink-300" />
      <text x={(X0 + X1) / 2} y={H - 8} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {xLabel}
      </text>
      <text x={16} y={midY} textAnchor="middle" transform={`rotate(-90 16 ${midY})`} className="fill-ink-500 text-[11px]">
        {yLabel}
      </text>
      <text x={X0 + 8} y={Y0 + 14} className="fill-ink-500 text-[10px]">
        {underLabel}
      </text>
      <text x={X1 - 8} y={Y0 + 14} textAnchor="end" className="fill-ink-500 text-[10px]">
        {overLabel}
      </text>
      <line x1={px(BEST)} y1={Y0} x2={px(BEST)} y2={Y1} strokeDasharray="4 4" className="stroke-ink-400" />
      <text x={px(BEST)} y={Y1 + 14} textAnchor="middle" className="fill-ink-700 text-[10px] font-medium">
        {bestLabel}
      </text>

      <path d={path(bias)} fill="none" strokeWidth={1.5} strokeDasharray="5 3" className="stroke-amber-500" />
      <path d={path(variance)} fill="none" strokeWidth={1.5} strokeDasharray="5 3" className="stroke-emerald-600" />
      <path d={path(train)} fill="none" strokeWidth={2} className="stroke-ink-400" />
      <path d={path(total)} fill="none" strokeWidth={2.5} className="stroke-accent-600" />
      <circle cx={px(BEST)} cy={py(total(BEST))} r={4} className="fill-accent-600" />

      <text x={px(0.92)} y={py(total(0.92)) - 8} textAnchor="end" className="fill-accent-700 text-[10px] font-medium">
        {testLabel}
      </text>
      <text x={px(0.98)} y={py(train(0.98)) - 8} textAnchor="end" className="fill-ink-500 text-[10px]">
        {trainLabel}
      </text>
      <text x={px(0.08)} y={py(bias(0.08)) - 8} className="fill-amber-700 text-[10px]">
        {biasLabel}
      </text>
      <text x={px(0.98)} y={py(variance(0.98)) + 16} textAnchor="end" className="fill-emerald-700 text-[10px]">
        {varianceLabel}
      </text>
    </svg>
  );
}
