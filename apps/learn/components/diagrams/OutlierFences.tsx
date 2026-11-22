/**
 * Ten values on a number line with the box from Q1 to Q3 and the IQR fences
 * (Q1 - 1.5 IQR, Q3 + 1.5 IQR). Points outside a fence are outliers.
 * Used by the outliers lesson (values 4,5,5,6,6,7,7,8,9,40: Q1 5.25, Q3 7.75,
 * fences 1.5 and 11.5).
 */
const W = 480;
const H = 150;
const X0 = 24;
const X1 = 456;
const MAX = 42;
const AXIS_Y = 100;

const VALUES = [4, 5, 5, 6, 6, 7, 7, 8, 9, 40];
const Q1 = 5.25;
const Q3 = 7.75;
const LOW = 1.5;
const HIGH = 11.5;

const px = (v: number) => X0 + (v / MAX) * (X1 - X0);

export default function OutlierFences({
  boxLabel = 'Q1 to Q3 (the middle half)',
  fenceLabel = 'Fence',
  outlierLabel = 'Outlier',
  insideLabel = 'Inside the fences',
}: {
  boxLabel?: string;
  fenceLabel?: string;
  outlierLabel?: string;
  insideLabel?: string;
}) {
  const counts = new Map<number, number>();
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${boxLabel}, ${fenceLabel}, ${outlierLabel}`} className="h-auto w-full">
      <line x1={X0} y1={AXIS_Y} x2={X1} y2={AXIS_Y} className="stroke-ink-300" />
      {[0, 10, 20, 30, 40].map((t) => (
        <g key={t}>
          <line x1={px(t)} y1={AXIS_Y} x2={px(t)} y2={AXIS_Y + 4} className="stroke-ink-300" />
          <text x={px(t)} y={AXIS_Y + 16} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {t}
          </text>
        </g>
      ))}
      <rect x={px(Q1)} y={AXIS_Y - 40} width={px(Q3) - px(Q1)} height={24} rx={3} className="fill-accent-50 stroke-accent-500" />
      <text x={px(Q1) + (px(Q3) - px(Q1)) / 2} y={AXIS_Y - 48} textAnchor="middle" className="fill-ink-700 text-[10px]">
        {boxLabel}
      </text>
      {[LOW, HIGH].map((f) => (
        <g key={f}>
          <line x1={px(f)} y1={AXIS_Y - 46} x2={px(f)} y2={AXIS_Y} strokeDasharray="4 3" className="stroke-ink-500" />
          <text x={px(f)} y={AXIS_Y + 30} textAnchor="middle" className="fill-ink-600 text-[10px]">
            {fenceLabel} {f}
          </text>
        </g>
      ))}
      {VALUES.map((v, i) => {
        const n = counts.get(v) ?? 0;
        counts.set(v, n + 1);
        const out = v < LOW || v > HIGH;
        return <circle key={i} cx={px(v)} cy={AXIS_Y - 6 - n * 8} r={3.4} className={out ? 'fill-ink-900' : 'fill-accent-500'} />;
      })}
      <text x={px(40)} y={AXIS_Y - 20} textAnchor="middle" className="fill-ink-900 text-[10px] font-medium">
        {outlierLabel}
      </text>
      <text x={X0} y={14} className="fill-ink-500 text-[10px]">
        {insideLabel}: 9
      </text>
    </svg>
  );
}
