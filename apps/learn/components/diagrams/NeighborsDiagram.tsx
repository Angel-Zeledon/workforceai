/**
 * A new point (the query) and its nearest labelled neighbours (k-nearest
 * neighbours lesson). Coordinates match the worked example: the query is at
 * (3, 3); k = 3 circles the three closest points.
 */
const PTS: { x: number; y: number; red: boolean; name: string }[] = [
  { x: 1, y: 1, red: true, name: 'A' },
  { x: 2, y: 3, red: true, name: 'B' },
  { x: 4, y: 4, red: false, name: 'C' },
  { x: 5, y: 2, red: false, name: 'D' },
  { x: 3, y: 5, red: false, name: 'E' },
  { x: 2, y: 2.5, red: true, name: 'F' },
];
const W = 480;
const H = 260;
const U = 40;
const sx = (x: number) => 60 + x * U;
const sy = (y: number) => H - 30 - y * U;

export default function NeighborsDiagram({
  labels = { query: 'New row', classA: 'Class red', classB: 'Class blue', k3: 'k = 3' },
}: {
  labels?: { query: string; classA: string; classB: string; k3: string };
}) {
  const r = Math.sqrt(2) * U + 4;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Six labelled points and a new point; a circle around the new point contains its three nearest neighbours"
      className="h-auto w-full"
    >
      <line x1={sx(0)} y1={sy(0)} x2={sx(6)} y2={sy(0)} className="stroke-ink-300" />
      <line x1={sx(0)} y1={sy(0)} x2={sx(0)} y2={sy(5.8)} className="stroke-ink-300" />
      <circle cx={sx(3)} cy={sy(3)} r={r} className="fill-accent-50 stroke-accent-500" strokeDasharray="5 4" />
      <text x={sx(3) + r * 0.72} y={sy(3) - r * 0.72 - 4} className="fill-accent-700 text-[10px] font-medium">
        {labels.k3}
      </text>
      {PTS.map((p) => (
        <g key={p.name}>
          <circle cx={sx(p.x)} cy={sy(p.y)} r={6} className={p.red ? 'fill-amber-500' : 'fill-accent-600'} />
          <text x={sx(p.x) + 9} y={sy(p.y) + 4} className="fill-ink-600 text-[10px]">
            {p.name}
          </text>
        </g>
      ))}
      <path
        d={`M${sx(3)},${sy(3) - 8} L${sx(3) + 7},${sy(3) + 5} L${sx(3) - 7},${sy(3) + 5} Z`}
        className="fill-ink-900"
      />
      <text x={sx(3) + 10} y={sy(3) + 18} className="fill-ink-800 text-[10px] font-medium">
        {labels.query}
      </text>
      <circle cx={340} cy={40} r={5} className="fill-amber-500" />
      <text x={350} y={44} className="fill-ink-600 text-[10px]">
        {labels.classA}
      </text>
      <circle cx={340} cy={60} r={5} className="fill-accent-600" />
      <text x={350} y={64} className="fill-ink-600 text-[10px]">
        {labels.classB}
      </text>
    </svg>
  );
}
