/**
 * One prediction explained: start at the base value (the average prediction),
 * add each feature's SHAP value, end at this row's prediction. Default values
 * are the lesson's worked example (house price in thousands); pass your own
 * steps to reuse it.
 */
const W = 480;
const ROW = 34;
const TOP = 30;
const LEFT = 118;
const RIGHT = 460;

export interface ShapStep {
  label: string;
  value: number;
}

const DEFAULT_STEPS: ShapStep[] = [
  { label: 'Size: 120 m2', value: 40 },
  { label: 'Age: 5 years', value: 15 },
  { label: 'Distance: 12 km', value: -30 },
];

export default function ShapWaterfall({
  base = 250,
  steps = DEFAULT_STEPS,
  baseLabel = 'Average prediction',
  finalLabel = 'This prediction',
}: {
  base?: number;
  steps?: ShapStep[];
  baseLabel?: string;
  finalLabel?: string;
}) {
  const final = steps.reduce((a, s) => a + s.value, base);
  const all = [base, final, ...steps.reduce<number[]>((acc, s) => [...acc, (acc[acc.length - 1] ?? base) + s.value], [])];
  const lo = Math.min(...all) - 20;
  const hi = Math.max(...all) + 20;
  const px = (v: number) => LEFT + ((v - lo) / (hi - lo)) * (RIGHT - LEFT);
  const rows = steps.length + 2;
  const H = TOP + rows * ROW + 6;
  let run = base;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${baseLabel} ${base}, ${finalLabel} ${final}`} className="h-auto w-full">
      <text x={LEFT - 8} y={TOP + 14} textAnchor="end" className="fill-ink-600 text-[10px]">
        {baseLabel}
      </text>
      <rect x={px(lo)} y={TOP} width={px(base) - px(lo)} height={18} rx={3} className="fill-ink-300" />
      <text x={px(base) + 6} y={TOP + 13} className="fill-ink-700 text-[10px] font-medium">
        {base}
      </text>
      {steps.map((s, i) => {
        const y = TOP + (i + 1) * ROW;
        const from = run;
        run += s.value;
        const x = px(Math.min(from, run));
        const w = Math.abs(px(run) - px(from));
        const up = s.value >= 0;
        return (
          <g key={s.label}>
            <line x1={px(from)} y1={y - ROW + 18} x2={px(from)} y2={y} strokeDasharray="2 3" className="stroke-ink-300" />
            <text x={LEFT - 8} y={y + 14} textAnchor="end" className="fill-ink-600 text-[10px]">
              {s.label}
            </text>
            <rect x={x} y={y} width={w} height={18} rx={3} className={up ? 'fill-accent-500' : 'fill-amber-500'} />
            <text x={x + w + 6} y={y + 13} className="fill-ink-700 text-[10px] font-medium">
              {up ? '+' : '-'}
              {Math.abs(s.value)}
            </text>
          </g>
        );
      })}
      <line
        x1={px(final)}
        y1={TOP + steps.length * ROW + 18}
        x2={px(final)}
        y2={TOP + (steps.length + 1) * ROW}
        strokeDasharray="2 3"
        className="stroke-ink-300"
      />
      <text x={LEFT - 8} y={TOP + (steps.length + 1) * ROW + 14} textAnchor="end" className="fill-ink-600 text-[10px]">
        {finalLabel}
      </text>
      <rect x={px(lo)} y={TOP + (steps.length + 1) * ROW} width={px(final) - px(lo)} height={18} rx={3} className="fill-ink-800" />
      <text x={px(final) + 6} y={TOP + (steps.length + 1) * ROW + 13} className="fill-ink-700 text-[10px] font-medium">
        {final}
      </text>
    </svg>
  );
}
