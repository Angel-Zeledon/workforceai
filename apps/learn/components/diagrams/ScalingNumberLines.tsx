/**
 * The same five incomes (20, 30, 40, 50, 100 thousand) before and after
 * three scalers, on four number lines. Standard: mean 48, population
 * standard deviation 27.86. Min-max: (x - 20) / 80. Robust: (x - 40) / 20,
 * where 40 is the median and 20 the interquartile range (30 to 50).
 * Shapes are identical in the first three rows; the outlier (100) is
 * highest in every row, but only the robust scaler keeps the other four
 * values well apart from each other.
 */
const W = 480;
const X0 = 150;
const X1 = 456;
const ROW = 46;

const RAW = [20, 30, 40, 50, 100];

interface Row {
  label: string;
  lo: number;
  hi: number;
  values: number[];
}

const ROWS: Row[] = [
  { label: 'Original', lo: 0, hi: 100, values: RAW },
  { label: 'Standard', lo: -2, hi: 2, values: [-1.01, -0.65, -0.29, 0.07, 1.87] },
  { label: 'Min-max', lo: 0, hi: 1, values: [0, 0.125, 0.25, 0.375, 1] },
  { label: 'Robust', lo: -1, hi: 3, values: [-1, -0.5, 0, 0.5, 3] },
];

export default function ScalingNumberLines({
  originalLabel = 'Original',
  standardLabel = 'Standard',
  minmaxLabel = 'Min-max',
  robustLabel = 'Robust',
}: {
  originalLabel?: string;
  standardLabel?: string;
  minmaxLabel?: string;
  robustLabel?: string;
}) {
  const labels = [originalLabel, standardLabel, minmaxLabel, robustLabel];
  const H = ROWS.length * ROW + 8;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={labels.join(', ')} className="h-auto w-full">
      {ROWS.map((r, i) => {
        const y = 26 + i * ROW;
        const px = (v: number) => X0 + ((v - r.lo) / (r.hi - r.lo)) * (X1 - X0);
        return (
          <g key={r.label}>
            <text x={8} y={y + 4} className="fill-ink-700 text-[11px] font-medium">
              {labels[i]}
            </text>
            <line x1={X0} y1={y} x2={X1} y2={y} className="stroke-ink-300" />
            <text x={X0} y={y + 16} textAnchor="middle" className="fill-ink-500 text-[9px]">
              {r.lo}
            </text>
            <text x={X1} y={y + 16} textAnchor="middle" className="fill-ink-500 text-[9px]">
              {r.hi}
            </text>
            {r.values.map((v, k) => (
              <circle key={k} cx={px(v)} cy={y} r={4} className={k === r.values.length - 1 ? 'fill-ink-900' : 'fill-accent-500'} />
            ))}
          </g>
        );
      })}
    </svg>
  );
}
