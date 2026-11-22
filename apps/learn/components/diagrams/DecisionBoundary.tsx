/**
 * Two classes in a 2D feature space separated by a straight decision boundary.
 * The score grows as you move away from the boundary towards class B. The
 * shaded band is the uncertain region where the probability is near one half.
 */
const A: [number, number][] = [
  [0.12, 0.2],
  [0.2, 0.42],
  [0.3, 0.15],
  [0.28, 0.6],
  [0.4, 0.34],
  [0.1, 0.7],
  [0.45, 0.62],
  [0.52, 0.12],
];
const B: [number, number][] = [
  [0.62, 0.55],
  [0.7, 0.85],
  [0.82, 0.62],
  [0.9, 0.9],
  [0.78, 0.35],
  [0.6, 0.88],
  [0.92, 0.5],
  [0.5, 0.78],
];

export default function DecisionBoundary({
  classA = 'Class A',
  classB = 'Class B',
  boundaryLabel = 'decision boundary',
  uncertainLabel = 'uncertain band',
  xLabel = 'feature 1',
  yLabel = 'feature 2',
  title = 'A decision boundary between two classes',
}: {
  classA?: string;
  classB?: string;
  boundaryLabel?: string;
  uncertainLabel?: string;
  xLabel?: string;
  yLabel?: string;
  title?: string;
}) {
  const x0 = 40;
  const x1 = 330;
  const yTop = 16;
  const yBot = 210;
  const sx = (x: number) => x0 + x * (x1 - x0);
  const sy = (y: number) => yBot - y * (yBot - yTop);
  // Boundary: x + 0.5*y = 0.78  =>  x = 0.78 - 0.5*y, a line that leans to the left going up.
  const bx = (y: number) => 0.78 - 0.5 * y;
  const band = 0.09;
  const poly = [
    [bx(0) - band, 0],
    [bx(0) + band, 0],
    [bx(1) + band, 1],
    [bx(1) - band, 1],
  ]
    .map(([x, y]) => `${sx(x).toFixed(1)},${sy(y).toFixed(1)}`)
    .join(' ');
  return (
    <svg viewBox="0 0 480 240" role="img" aria-label={title} className="h-auto w-full">
      <rect x={x0} y={yTop} width={x1 - x0} height={yBot - yTop} className="fill-surface stroke-ink-200" />
      <polygon points={poly} className="fill-accent-100" />
      <line x1={sx(bx(0))} y1={sy(0)} x2={sx(bx(1))} y2={sy(1)} className="stroke-accent-600" strokeWidth={2} />
      {A.map(([x, y], i) => (
        <circle key={`a${i}`} cx={sx(x)} cy={sy(y)} r={4.5} className="fill-ink-700" />
      ))}
      {B.map(([x, y], i) => (
        <rect key={`b${i}`} x={sx(x) - 4} y={sy(y) - 4} width={8} height={8} className="fill-accent-500" />
      ))}
      <text x={x1} y={yBot + 16} textAnchor="end" className="fill-ink-500 text-[10px]">
        {xLabel}
      </text>
      <text x={x0 + 4} y={yTop + 12} className="fill-ink-500 text-[10px]">
        {yLabel}
      </text>
      <g transform="translate(350,60)" className="text-[10px]">
        <circle cx={5} cy={0} r={4.5} className="fill-ink-700" />
        <text x={16} y={3} className="fill-ink-700">
          {classA}
        </text>
        <rect x={1} y={20} width={8} height={8} className="fill-accent-500" />
        <text x={16} y={27} className="fill-ink-700">
          {classB}
        </text>
        <line x1={0} y1={50} x2={10} y2={50} className="stroke-accent-600" strokeWidth={2} />
        <text x={16} y={53} className="fill-ink-700">
          {boundaryLabel}
        </text>
        <rect x={0} y={68} width={10} height={10} className="fill-accent-100" />
        <text x={16} y={77} className="fill-ink-700">
          {uncertainLabel}
        </text>
      </g>
    </svg>
  );
}
