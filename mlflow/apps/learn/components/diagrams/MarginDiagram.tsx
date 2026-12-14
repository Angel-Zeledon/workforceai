/**
 * Two classes separated by a line with the widest possible margin; the points
 * touching the margin are the support vectors (support vector machines lesson).
 */
const W = 480;
const H = 250;

const NEG: [number, number][] = [
  [70, 70],
  [110, 120],
  [60, 150],
  [140, 60],
  [150, 150],
];
const POS: [number, number][] = [
  [330, 80],
  [370, 140],
  [300, 180],
  [400, 70],
  [350, 200],
];

export default function MarginDiagram({
  labels = { boundary: 'Decision boundary', margin: 'Margin', support: 'Support vectors' },
}: {
  labels?: { boundary: string; margin: string; support: string };
}) {
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Two groups of points separated by a line, with a margin band on each side touching the closest points"
      className="h-auto w-full"
    >
      <rect x={196} y={10} width={88} height={H - 20} className="fill-accent-50" />
      <line x1={196} y1={10} x2={196} y2={H - 10} strokeDasharray="5 4" className="stroke-accent-400" />
      <line x1={284} y1={10} x2={284} y2={H - 10} strokeDasharray="5 4" className="stroke-accent-400" />
      <line x1={240} y1={10} x2={240} y2={H - 10} strokeWidth={2.5} className="stroke-accent-600" />
      <text x={240} y={H - 2} textAnchor="middle" className="fill-accent-700 text-[10px] font-medium">
        {labels.boundary}
      </text>
      <line x1={198} y1={34} x2={282} y2={34} className="stroke-ink-500" />
      <text x={240} y={28} textAnchor="middle" className="fill-ink-600 text-[10px]">
        {labels.margin}
      </text>
      {NEG.map(([x, y]) => (
        <circle key={`n${x}-${y}`} cx={x} cy={y} r={5.5} className="fill-ink-700" />
      ))}
      {POS.map(([x, y]) => (
        <circle key={`p${x}-${y}`} cx={x} cy={y} r={5.5} className="fill-amber-500" />
      ))}
      {[[196, 100], [284, 130]].map(([x, y]) => (
        <g key={x}>
          <circle cx={x} cy={y} r={5.5} className={x < 240 ? 'fill-ink-700' : 'fill-amber-500'} />
          <circle cx={x} cy={y} r={10} fill="none" strokeWidth={2} className="stroke-accent-600" />
        </g>
      ))}
      <text x={188} y={122} textAnchor="end" className="fill-accent-700 text-[10px]">
        {labels.support}
      </text>
      <text x={296} y={152} className="fill-accent-700 text-[10px]">
        {labels.support}
      </text>
    </svg>
  );
}
