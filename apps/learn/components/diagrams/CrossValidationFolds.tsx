/**
 * How rows are split into folds. One bar per round; the highlighted blocks
 * are the validation part of that round.
 *
 *   <CrossValidationFolds variant="kfold" />       5-fold
 *   <CrossValidationFolds variant="stratified" />  5-fold, dots = minority class, same share per fold
 *   <CrossValidationFolds variant="group" />       whole groups (G1..G7) stay on one side
 *   <CrossValidationFolds variant="timeseries" />  expanding window, never validates on the past
 */
type Variant = 'kfold' | 'stratified' | 'group' | 'timeseries';
type Kind = 'train' | 'valid' | 'unused';

const W = 480;
const ROW = 26;
const LEFT = 66;
const RIGHT = 470;
const K = 5;
const CELLS = 20;
/** Group sizes in cells (sum = CELLS). */
const GROUPS = [3, 2, 4, 2, 3, 2, 4];

const FILL: Record<Kind, string> = {
  train: 'fill-ink-200',
  valid: 'fill-accent-500',
  unused: 'fill-surface stroke-ink-300',
};

interface Block {
  x0: number;
  x1: number;
  kind: Kind;
  group?: number;
}

function groupStarts(): number[] {
  const out: number[] = [];
  let acc = 0;
  for (const g of GROUPS) {
    out.push(acc);
    acc += g;
  }
  return out;
}

function blocks(variant: Variant, r: number): Block[] {
  if (variant === 'timeseries') {
    const step = CELLS / (K + 1);
    const trainEnd = step * (r + 1);
    const validEnd = trainEnd + step;
    const out: Block[] = [
      { x0: 0, x1: trainEnd, kind: 'train' },
      { x0: trainEnd, x1: validEnd, kind: 'valid' },
    ];
    if (validEnd < CELLS - 0.01) out.push({ x0: validEnd, x1: CELLS, kind: 'unused' });
    return out;
  }
  if (variant === 'group') {
    const starts = groupStarts();
    // Groups are dealt to folds round-robin: round r validates groups with index % K === r.
    return GROUPS.map((g, gi) => ({ x0: starts[gi], x1: starts[gi] + g, kind: gi % K === r ? 'valid' : 'train', group: gi }));
  }
  const size = CELLS / K;
  return Array.from({ length: K }, (_, f) => ({ x0: f * size, x1: (f + 1) * size, kind: f === r ? 'valid' : 'train' }));
}

export default function CrossValidationFolds({
  variant = 'kfold',
  roundLabel = 'Round',
  trainLabel = 'Train',
  validLabel = 'Validate',
  unusedLabel = 'Not used yet',
  timeLabel = 'Time',
}: {
  variant?: Variant;
  roundLabel?: string;
  trainLabel?: string;
  validLabel?: string;
  unusedLabel?: string;
  timeLabel?: string;
}) {
  const cw = (RIGHT - LEFT) / CELLS;
  const top = variant === 'group' ? 24 : 10;
  const height = top + K * ROW + 26;
  return (
    <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={`${variant} cross-validation, ${K} rounds`} className="h-auto w-full">
      {Array.from({ length: K }, (_, r) => {
        const y = top + r * ROW;
        return (
          <g key={r}>
            <text x={LEFT - 10} y={y + 13} textAnchor="end" className="fill-ink-500 text-[10px]">
              {roundLabel} {r + 1}
            </text>
            {blocks(variant, r).map((b) => (
              <g key={`${b.x0}-${b.kind}`}>
                <rect
                  x={LEFT + b.x0 * cw + 1}
                  y={y}
                  width={Math.max(0, (b.x1 - b.x0) * cw - 2)}
                  height={ROW - 8}
                  rx={4}
                  className={FILL[b.kind]}
                  strokeDasharray={b.kind === 'unused' ? '3 3' : undefined}
                />
                {variant === 'group' && r === 0 && b.group !== undefined && (
                  <text x={LEFT + ((b.x0 + b.x1) / 2) * cw} y={top - 8} textAnchor="middle" className="fill-ink-500 text-[9px]">
                    G{b.group + 1}
                  </text>
                )}
              </g>
            ))}
            {variant === 'stratified' &&
              Array.from({ length: CELLS }, (_, c) =>
                c % 4 === 1 ? (
                  <circle key={c} cx={LEFT + (c + 0.5) * cw} cy={y + (ROW - 8) / 2} r={2.6} className="fill-ink-900" />
                ) : null,
              )}
          </g>
        );
      })}
      <g transform={`translate(${LEFT},${top + K * ROW + 6})`} className="text-[10px]">
        <rect width={12} height={10} rx={2} className="fill-ink-200" />
        <text x={17} y={9} className="fill-ink-600">
          {trainLabel}
        </text>
        <rect x={74} width={12} height={10} rx={2} className="fill-accent-500" />
        <text x={91} y={9} className="fill-ink-600">
          {validLabel}
        </text>
        {variant === 'timeseries' && (
          <>
            <rect x={160} width={12} height={10} rx={2} strokeDasharray="3 3" className="fill-surface stroke-ink-300" />
            <text x={177} y={9} className="fill-ink-600">
              {unusedLabel}
            </text>
            <text x={RIGHT - LEFT} y={9} textAnchor="end" className="fill-ink-500">
              {timeLabel} &#8594;
            </text>
          </>
        )}
      </g>
    </svg>
  );
}
