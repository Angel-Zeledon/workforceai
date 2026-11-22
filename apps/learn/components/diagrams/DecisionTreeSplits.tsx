/**
 * One question of a decision tree (left) and the way it cuts the feature axis
 * (right). Matches the worked example: churn by tenure in months, split at 7.5.
 */
const W = 480;
const H = 220;

function Node({
  x,
  y,
  w = 112,
  lines,
  leaf = false,
  strong = false,
}: {
  x: number;
  y: number;
  w?: number;
  lines: string[];
  leaf?: boolean;
  strong?: boolean;
}) {
  const h = 12 + lines.length * 14;
  const cls = leaf
    ? strong
      ? 'fill-accent-50 stroke-accent-400'
      : 'fill-surface stroke-ink-300'
    : 'fill-surface stroke-ink-400';
  return (
    <g>
      <rect x={x - w / 2} y={y} width={w} height={h} rx={leaf ? 12 : 6} className={cls} />
      {lines.map((t, i) => (
        <text
          key={t}
          x={x}
          y={y + 17 + i * 14}
          textAnchor="middle"
          className={`text-[10px] ${i === 0 ? 'fill-ink-800 font-medium' : 'fill-ink-500'}`}
        >
          {t}
        </text>
      ))}
    </g>
  );
}

const ROWS: [number, number][] = [
  [2, 1],
  [4, 1],
  [6, 1],
  [9, 0],
  [12, 0],
  [18, 1],
  [24, 0],
  [30, 0],
];

export default function DecisionTreeSplits({
  labels = { yes: 'yes', no: 'no', churn: 'churn', stay: 'stay', axis: 'tenure (months)' },
}: {
  labels?: { yes: string; no: string; churn: string; stay: string; axis: string };
}) {
  const ax = (m: number) => 292 + (m / 32) * 178;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="A decision tree with one question and two leaves, next to the tenure axis cut in two regions at 7.5 months"
      className="h-auto w-full"
    >
      <g className="stroke-ink-300">
        <line x1={118} y1={52} x2={62} y2={112} />
        <line x1={118} y1={52} x2={176} y2={112} />
      </g>
      <text x={76} y={88} className="fill-ink-500 text-[10px]">
        {labels.yes}
      </text>
      <text x={158} y={88} className="fill-ink-500 text-[10px]">
        {labels.no}
      </text>
      <Node x={118} y={12} w={128} lines={['tenure < 7.5 ?', '8 rows, impurity 0.50']} />
      <Node x={62} y={112} w={104} leaf strong lines={[labels.churn, '3 of 3 rows', 'impurity 0']} />
      <Node x={176} y={112} w={104} leaf lines={[labels.stay, '4 of 5 rows', 'impurity 0.32']} />
      <text x={292} y={24} className="fill-ink-700 text-[11px] font-medium">
        {labels.axis}
      </text>
      <rect x={ax(0)} y={56} width={ax(7.5) - ax(0)} height={34} className="fill-accent-100" />
      <rect x={ax(7.5)} y={56} width={ax(32) - ax(7.5)} height={34} className="fill-ink-100" />
      <line x1={ax(0)} y1={73} x2={ax(32)} y2={73} className="stroke-ink-300" />
      <line x1={ax(7.5)} y1={48} x2={ax(7.5)} y2={98} strokeWidth={2} className="stroke-accent-600" />
      {ROWS.map(([m, c]) => (
        <circle key={m} cx={ax(m)} cy={73} r={4.5} className={c ? 'fill-amber-500' : 'fill-ink-700'} />
      ))}
      {[0, 7.5, 15, 30].map((m) => (
        <text key={m} x={ax(m)} y={114} textAnchor="middle" className="fill-ink-500 text-[10px]">
          {m}
        </text>
      ))}
      <circle cx={300} cy={148} r={4.5} className="fill-amber-500" />
      <text x={310} y={152} className="fill-ink-600 text-[10px]">
        {labels.churn}
      </text>
      <circle cx={380} cy={148} r={4.5} className="fill-ink-700" />
      <text x={390} y={152} className="fill-ink-600 text-[10px]">
        {labels.stay}
      </text>
    </svg>
  );
}
