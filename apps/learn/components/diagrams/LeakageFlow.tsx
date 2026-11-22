/**
 * Two preprocessing orders. Top: the scaler is fitted on all rows and only
 * then split (the test rows influenced the training data). Bottom: split
 * first, fit on the training rows only, apply to the test rows.
 */
const W = 480;
const H = 170;

function Box({ x, y, w, label, tone }: { x: number; y: number; w: number; label: string; tone: 'plain' | 'bad' | 'good' }) {
  const cls = tone === 'bad' ? 'fill-surface stroke-ink-900' : tone === 'good' ? 'fill-accent-50 stroke-accent-500' : 'fill-ink-100 stroke-ink-300';
  return (
    <g>
      <rect x={x} y={y} width={w} height={34} rx={6} className={cls} />
      <text x={x + w / 2} y={y + 21} textAnchor="middle" className="fill-ink-800 text-[10px]">
        {label}
      </text>
    </g>
  );
}

function Arrow({ x0, x1, y }: { x0: number; x1: number; y: number }) {
  return (
    <g>
      <line x1={x0} y1={y} x2={x1 - 4} y2={y} className="stroke-ink-400" />
      <path d={`M${x1 - 6},${y - 3} L${x1},${y} L${x1 - 6},${y + 3}`} className="fill-none stroke-ink-400" />
    </g>
  );
}

export default function LeakageFlow({
  wrongTitle = 'Leaky: fit before splitting',
  rightTitle = 'Correct: split, then fit on train only',
  allRows = 'All rows',
  fitAll = 'Fit scaler on all rows',
  split = 'Split',
  splitFirst = 'Split',
  fitTrain = 'Fit scaler on train',
  applyTest = 'Apply to test',
}: {
  wrongTitle?: string;
  rightTitle?: string;
  allRows?: string;
  fitAll?: string;
  split?: string;
  splitFirst?: string;
  fitTrain?: string;
  applyTest?: string;
}) {
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${wrongTitle}; ${rightTitle}`} className="h-auto w-full">
      <text x={8} y={16} className="fill-ink-700 text-[11px] font-medium">
        {wrongTitle}
      </text>
      <Box x={8} y={26} w={96} label={allRows} tone="plain" />
      <Arrow x0={104} x1={140} y={43} />
      <Box x={140} y={26} w={170} label={fitAll} tone="bad" />
      <Arrow x0={310} x1={346} y={43} />
      <Box x={346} y={26} w={126} label={split} tone="plain" />
      <text x={8} y={104} className="fill-ink-700 text-[11px] font-medium">
        {rightTitle}
      </text>
      <Box x={8} y={114} w={96} label={splitFirst} tone="plain" />
      <Arrow x0={104} x1={140} y={131} />
      <Box x={140} y={114} w={170} label={fitTrain} tone="good" />
      <Arrow x0={310} x1={346} y={131} />
      <Box x={346} y={114} w={126} label={applyTest} tone="good" />
    </svg>
  );
}
