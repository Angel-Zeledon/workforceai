/**
 * Three trees, each trained on its own bootstrap sample, vote on one row
 * (random forest lesson). The vote counts match the worked example text.
 */
const W = 480;
const H = 220;

const TREES = [
  { x: 20, vote: 1 },
  { x: 140, vote: 0 },
  { x: 260, vote: 1 },
];

function MiniTree({ x, vote, label, yes, no }: { x: number; vote: number; label: string; yes: string; no: string }) {
  return (
    <g transform={`translate(${x},18)`}>
      <rect x={0} y={0} width={100} height={96} rx={8} className="fill-surface stroke-ink-200" />
      <text x={50} y={15} textAnchor="middle" className="fill-ink-700 text-[10px] font-medium">
        {label}
      </text>
      <g className="stroke-ink-300">
        <line x1={50} y1={34} x2={30} y2={54} />
        <line x1={50} y1={34} x2={70} y2={54} />
        <line x1={70} y1={64} x2={58} y2={78} />
        <line x1={70} y1={64} x2={84} y2={78} />
      </g>
      <circle cx={50} cy={30} r={5} className="fill-ink-400" />
      <circle cx={30} cy={58} r={5} className={vote ? 'fill-amber-500' : 'fill-ink-700'} />
      <circle cx={70} cy={60} r={5} className="fill-ink-400" />
      <circle cx={58} cy={82} r={4.5} className="fill-ink-700" />
      <circle cx={84} cy={82} r={4.5} className="fill-amber-500" />
      <rect x={14} y={104} width={72} height={24} rx={12} className={vote ? 'fill-amber-50 stroke-amber-500' : 'fill-ink-100 stroke-ink-400'} />
      <text x={50} y={120} textAnchor="middle" className="fill-ink-800 text-[10px] font-medium">
        {vote ? yes : no}
      </text>
    </g>
  );
}

export default function ForestVote({
  labels = { tree: 'Tree', yes: 'votes churn', no: 'votes stay', result: 'Forest: 2 of 3 vote churn', row: 'One customer row' },
}: {
  labels?: { tree: string; yes: string; no: string; result: string; row: string };
}) {
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Three decision trees each cast a vote for the same row; the forest returns the majority"
      className="h-auto w-full"
    >
      {TREES.map((t, i) => (
        <MiniTree key={t.x} x={t.x} vote={t.vote} label={`${labels.tree} ${i + 1}`} yes={labels.yes} no={labels.no} />
      ))}
      <g className="stroke-ink-300">
        <line x1={70} y1={146} x2={190} y2={178} />
        <line x1={190} y1={146} x2={190} y2={178} />
        <line x1={310} y1={146} x2={190} y2={178} />
      </g>
      <rect x={90} y={178} width={200} height={32} rx={16} className="fill-accent-50 stroke-accent-500" />
      <text x={190} y={198} textAnchor="middle" className="fill-accent-700 text-[11px] font-medium">
        {labels.result}
      </text>
      <text x={388} y={80} className="fill-ink-600 text-[10px]">
        {labels.row}
      </text>
      <rect x={388} y={90} width={80} height={34} rx={6} className="fill-ink-100 stroke-ink-300" />
      <text x={428} y={111} textAnchor="middle" className="fill-ink-500 text-[10px]">
        x1 x2 x3 ...
      </text>
      <line x1={388} y1={104} x2={370} y2={104} className="stroke-ink-300" />
    </svg>
  );
}
