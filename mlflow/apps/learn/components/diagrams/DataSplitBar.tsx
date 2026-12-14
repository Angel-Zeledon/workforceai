/**
 * One dataset cut into a training part and a hold-out test part, with the
 * training part cut again into folds for validation. Default shares: 70%
 * train, 30% test, 5 folds.
 */
const W = 480;
const H = 112;
const X0 = 8;
const X1 = 472;
const TRAIN = 0.7;
const FOLDS = 5;

export default function DataSplitBar({
  allLabel = 'All rows (100%)',
  trainLabel = 'Training part (70%)',
  testLabel = 'Test (30%)',
  foldLabel = 'Fold',
  validLabel = 'Validation in this round',
  testNote = 'Used once, at the end',
}: {
  allLabel?: string;
  trainLabel?: string;
  testLabel?: string;
  foldLabel?: string;
  validLabel?: string;
  testNote?: string;
}) {
  const full = X1 - X0;
  const trainW = full * TRAIN;
  const foldW = trainW / FOLDS;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${allLabel}; ${trainLabel}; ${testLabel}`} className="h-auto w-full">
      <text x={X0} y={14} className="fill-ink-500 text-[10px]">
        {allLabel}
      </text>
      <rect x={X0 + 1} y={20} width={trainW - 2} height={26} rx={4} className="fill-ink-200" />
      <text x={X0 + trainW / 2} y={37} textAnchor="middle" className="fill-ink-800 text-[11px]">
        {trainLabel}
      </text>
      <rect x={X0 + trainW + 1} y={20} width={full - trainW - 2} height={26} rx={4} className="fill-ink-900" />
      <text x={X0 + trainW + (full - trainW) / 2} y={37} textAnchor="middle" className="fill-surface text-[11px]">
        {testLabel}
      </text>
      <path d={`M${X0 + trainW / 2},48 L${X0 + trainW / 2},58`} className="stroke-ink-400" />
      {Array.from({ length: FOLDS }, (_, i) => (
        <g key={i}>
          <rect x={X0 + i * foldW + 1} y={60} width={foldW - 2} height={22} rx={4} className={i === FOLDS - 1 ? 'fill-accent-500' : 'fill-ink-200'} />
          <text x={X0 + i * foldW + foldW / 2} y={75} textAnchor="middle" className={`${i === FOLDS - 1 ? 'fill-surface' : 'fill-ink-700'} text-[10px]`}>
            {foldLabel} {i + 1}
          </text>
        </g>
      ))}
      <text x={X0 + trainW} y={98} textAnchor="end" className="fill-ink-600 text-[10px]">
        {validLabel}: {foldLabel} {FOLDS}
      </text>
      <text x={X1} y={60} textAnchor="end" className="fill-ink-600 text-[10px]">
        {testNote}
      </text>
    </svg>
  );
}
