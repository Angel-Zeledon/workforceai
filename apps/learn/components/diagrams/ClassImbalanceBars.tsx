/**
 * A 1,000-row target with 950 majority and 50 minority rows, drawn as a
 * stacked bar, and the same mix after a stratified 70/30 split (665 + 35
 * train, 285 + 15 test). A model that always predicts the majority class
 * scores 95% accuracy and finds no minority row.
 */
const W = 480;
const H = 150;
const X0 = 8;
const X1 = 472;

function Bar({ y, total, minority, label, x0, x1 }: { y: number; total: number; minority: number; label: string; x0: number; x1: number }) {
  const w = x1 - x0;
  const mw = Math.max(3, (minority / total) * w);
  return (
    <g>
      <text x={x0} y={y - 6} className="fill-ink-600 text-[10px]">
        {label}
      </text>
      <rect x={x0} y={y} width={w - mw - 1} height={20} rx={3} className="fill-ink-200" />
      <rect x={x0 + w - mw} y={y} width={mw} height={20} rx={3} className="fill-accent-500" />
    </g>
  );
}

export default function ClassImbalanceBars({
  allLabel = '1,000 rows: 950 majority, 50 minority (19 to 1)',
  trainLabel = 'Train: 665 + 35',
  testLabel = 'Test: 285 + 15',
  trapLabel = 'Always predicting the majority class: 95% accuracy, 0 minority rows found',
}: {
  allLabel?: string;
  trainLabel?: string;
  testLabel?: string;
  trapLabel?: string;
}) {
  const split = X0 + (X1 - X0) * 0.7;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${allLabel}; ${trainLabel}; ${testLabel}`} className="h-auto w-full">
      <Bar y={22} total={1000} minority={50} label={allLabel} x0={X0} x1={X1} />
      <Bar y={78} total={700} minority={35} label={trainLabel} x0={X0} x1={split - 4} />
      <Bar y={78} total={300} minority={15} label={testLabel} x0={split + 4} x1={X1} />
      <text x={X0} y={132} className="fill-ink-800 text-[11px] font-medium">
        {trapLabel}
      </text>
    </svg>
  );
}
