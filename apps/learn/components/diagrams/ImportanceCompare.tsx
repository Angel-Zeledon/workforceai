/**
 * Two bar charts for the same model: built-in (impurity) importance and
 * permutation importance. Two near-copies of one feature (Size and Size copy)
 * split the built-in credit but, when permuted, each still hurts little
 * because the other copy covers for it. Values are illustrative.
 */
const W = 480;
const H = 200;
const NAMES_W = 70;
const BAR_H = 16;
const ROW = 30;
const TOP = 30;
const PW = 130;

const FEATURES = ['Size', 'Size copy', 'Age', 'Noise'];
const BUILT_IN = [0.3, 0.28, 0.32, 0.1];
const PERMUTATION = [0.05, 0.04, 0.3, 0.0];

function Panel({ x0, title, values, cls, max }: { x0: number; title: string; values: number[]; cls: string; max: number }) {
  return (
    <g>
      <text x={x0} y={16} className="fill-ink-700 text-[11px] font-medium">
        {title}
      </text>
      {FEATURES.map((_, i) => (
        <rect
          key={i}
          x={x0 + NAMES_W}
          y={TOP + i * ROW}
          width={Math.max(1, (values[i] / max) * PW)}
          height={BAR_H}
          rx={3}
          className={cls}
        />
      ))}
      {values.map((v, i) => (
        <text key={i} x={x0 + NAMES_W + Math.max(1, (v / max) * PW) + 5} y={TOP + i * ROW + 12} className="fill-ink-600 text-[10px]">
          {v.toFixed(2)}
        </text>
      ))}
    </g>
  );
}

export default function ImportanceCompare({
  builtInTitle = 'Built-in importance',
  permutationTitle = 'Permutation importance',
  names = FEATURES,
}: {
  builtInTitle?: string;
  permutationTitle?: string;
  names?: string[];
}) {
  const left = 6;
  const right = 246;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${builtInTitle}; ${permutationTitle}`} className="h-auto w-full">
      {names.map((n, i) => (
        <g key={i}>
          <text x={left + NAMES_W - 6} y={TOP + i * ROW + 12} textAnchor="end" className="fill-ink-600 text-[10px]">
            {n}
          </text>
          <text x={right + NAMES_W - 6} y={TOP + i * ROW + 12} textAnchor="end" className="fill-ink-600 text-[10px]">
            {n}
          </text>
        </g>
      ))}
      <Panel x0={left} title={builtInTitle} values={BUILT_IN} cls="fill-ink-300" max={0.4} />
      <Panel x0={right} title={permutationTitle} values={PERMUTATION} cls="fill-accent-500" max={0.4} />
      <line x1={left + NAMES_W} y1={TOP - 4} x2={left + NAMES_W} y2={TOP + 4 * ROW - 8} className="stroke-ink-300" />
      <line x1={right + NAMES_W} y1={TOP - 4} x2={right + NAMES_W} y2={TOP + 4 * ROW - 8} className="stroke-ink-300" />
    </svg>
  );
}
