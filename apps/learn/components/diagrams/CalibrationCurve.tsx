/**
 * Reliability diagram: mean predicted probability per bin against the
 * observed share of positives. The diagonal is perfect calibration. Defaults
 * to the over-confident model in the calibration lesson.
 */
const S = 240;
const L = 56;
const T = 20;

const px = (x: number) => L + x * S;
const py = (y: number) => T + (1 - y) * S;

export default function CalibrationCurve({
  bins = [
    [0.1, 0.05],
    [0.3, 0.18],
    [0.5, 0.42],
    [0.7, 0.58],
    [0.9, 0.78],
  ],
  xLabel = 'Mean predicted probability',
  yLabel = 'Observed share of positives',
  modelLabel = 'Model',
  perfectLabel = 'Perfectly calibrated',
}: {
  bins?: Array<[number, number]>;
  xLabel?: string;
  yLabel?: string;
  modelLabel?: string;
  perfectLabel?: string;
}) {
  const d = bins.map(([x, y], i) => `${i ? 'L' : 'M'}${px(x)},${py(y)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${L + S + 150} ${T + S + 44}`} role="img" aria-label={`${modelLabel}, ${perfectLabel}`} className="h-auto w-full max-w-xl">
      <rect x={L} y={T} width={S} height={S} fill="none" className="stroke-ink-300" />
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <text x={px(v)} y={T + S + 14} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {v}
          </text>
          <text x={L - 6} y={py(v) + 3} textAnchor="end" className="fill-ink-500 text-[10px]">
            {v}
          </text>
        </g>
      ))}
      <line x1={px(0)} y1={py(0)} x2={px(1)} y2={py(1)} strokeDasharray="4 4" className="stroke-ink-400" />
      {bins.map(([x, y]) => (
        <line key={x} x1={px(x)} y1={py(x)} x2={px(x)} y2={py(y)} strokeWidth={1.5} className="stroke-amber-500" />
      ))}
      <path d={d} fill="none" strokeWidth={2.5} className="stroke-accent-600" />
      {bins.map(([x, y]) => (
        <circle key={x} cx={px(x)} cy={py(y)} r={4} className="fill-accent-600" />
      ))}
      <text x={L + S / 2} y={T + S + 34} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {xLabel}
      </text>
      <text x={14} y={T + S / 2} textAnchor="middle" transform={`rotate(-90 14 ${T + S / 2})`} className="fill-ink-500 text-[11px]">
        {yLabel}
      </text>
      <text x={L + S + 10} y={py(0.6)} className="fill-accent-700 text-[11px] font-medium">
        {modelLabel}
      </text>
      <text x={L + S + 10} y={py(0.95)} className="fill-ink-500 text-[10px]">
        {perfectLabel}
      </text>
    </svg>
  );
}
