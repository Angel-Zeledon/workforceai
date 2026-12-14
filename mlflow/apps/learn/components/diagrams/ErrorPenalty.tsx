/**
 * How much one error costs under MAE (linear) and RMSE/MSE (squared).
 * Used by the regression metrics lesson. Labels are props for translation.
 */
const W = 480;
const H = 260;
const X0 = 52;
const X1 = 456;
const Y0 = 24;
const Y1 = 208;
const EMAX = 4;
const VMAX = 16;

const px = (e: number) => X0 + (e / EMAX) * (X1 - X0);
const py = (v: number) => Y1 - (v / VMAX) * (Y1 - Y0);

function path(f: (e: number) => number): string {
  const pts: string[] = [];
  for (let i = 0; i <= 40; i++) {
    const e = (i / 40) * EMAX;
    pts.push(`${i ? 'L' : 'M'}${px(e).toFixed(1)},${py(f(e)).toFixed(1)}`);
  }
  return pts.join(' ');
}

export default function ErrorPenalty({
  xLabel = 'Size of one error',
  yLabel = 'Penalty',
  linearLabel = 'Absolute error (MAE)',
  squaredLabel = 'Squared error (MSE, RMSE)',
}: {
  xLabel?: string;
  yLabel?: string;
  linearLabel?: string;
  squaredLabel?: string;
}) {
  const midY = (Y0 + Y1) / 2;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${linearLabel}, ${squaredLabel}`} className="h-auto w-full">
      <line x1={X0} y1={Y1} x2={X1} y2={Y1} className="stroke-ink-300" />
      <line x1={X0} y1={Y0} x2={X0} y2={Y1} className="stroke-ink-300" />
      {[0, 1, 2, 3, 4].map((e) => (
        <g key={e}>
          <line x1={px(e)} y1={Y1} x2={px(e)} y2={Y1 + 4} className="stroke-ink-300" />
          <text x={px(e)} y={Y1 + 16} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {e}
          </text>
        </g>
      ))}
      <text x={(X0 + X1) / 2} y={H - 8} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {xLabel}
      </text>
      <text x={16} y={midY} textAnchor="middle" transform={`rotate(-90 16 ${midY})`} className="fill-ink-500 text-[11px]">
        {yLabel}
      </text>
      <path d={path((e) => e)} fill="none" strokeWidth={2} className="stroke-ink-400" />
      <path d={path((e) => e * e)} fill="none" strokeWidth={2.5} className="stroke-accent-600" />
      <circle cx={px(4)} cy={py(4)} r={3.5} className="fill-ink-500" />
      <circle cx={px(4)} cy={py(16)} r={4} className="fill-accent-600" />
      <text x={px(3.9)} y={py(4) + 16} textAnchor="end" className="fill-ink-500 text-[10px]">
        {linearLabel}
      </text>
      <text x={px(3.2)} y={py(10.2) - 6} textAnchor="end" className="fill-accent-700 text-[10px] font-medium">
        {squaredLabel}
      </text>
    </svg>
  );
}
