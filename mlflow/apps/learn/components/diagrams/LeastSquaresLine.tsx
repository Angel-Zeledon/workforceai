/**
 * Five points, the least-squares line through them and the vertical
 * residuals whose squares the fit minimises (linear regression lesson).
 * Numbers match the worked example: slope 1.99, intercept 0.05.
 */
const PTS: [number, number][] = [
  [1, 2.1],
  [2, 3.9],
  [3, 6.2],
  [4, 7.8],
  [5, 10.1],
];
const SLOPE = 1.99;
const ICPT = 0.05;

const W = 480;
const H = 250;
const L = 48;
const R = 24;
const T = 20;
const B = 38;
const sx = (x: number) => L + (x / 6) * (W - L - R);
const sy = (y: number) => H - B - (y / 12) * (H - T - B);

export default function LeastSquaresLine({
  labels = { x: 'Input x', y: 'Target y', residual: 'residual', line: 'Fitted line' },
}: {
  labels?: { x: string; y: string; residual: string; line: string };
}) {
  const my = (T + H - B) / 2;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${labels.line}: points, the line and the vertical ${labels.residual} of each point`}
      className="h-auto w-full"
    >
      <line x1={L} y1={H - B} x2={W - R} y2={H - B} className="stroke-ink-300" />
      <line x1={L} y1={T} x2={L} y2={H - B} className="stroke-ink-300" />
      <text x={(L + W - R) / 2} y={H - 10} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {labels.x}
      </text>
      <text x={14} y={my} textAnchor="middle" transform={`rotate(-90 14 ${my})`} className="fill-ink-500 text-[11px]">
        {labels.y}
      </text>
      <line
        x1={sx(0.4)}
        y1={sy(ICPT + SLOPE * 0.4)}
        x2={sx(5.6)}
        y2={sy(ICPT + SLOPE * 5.6)}
        strokeWidth={2.5}
        className="stroke-accent-600"
      />
      <text x={sx(0.5)} y={sy(ICPT + SLOPE * 0.5) - 18} className="fill-accent-700 text-[11px] font-medium">
        {labels.line}
      </text>
      {PTS.map(([x, y], i) => {
        const yh = ICPT + SLOPE * x;
        return (
          <g key={x}>
            <line x1={sx(x)} y1={sy(y)} x2={sx(x)} y2={sy(yh)} strokeWidth={2} className="stroke-amber-500" />
            <circle cx={sx(x)} cy={sy(y)} r={4.5} className="fill-ink-800" />
            {i === 2 && (
              <text x={sx(x) + 8} y={(sy(y) + sy(yh)) / 2 + 3} className="fill-amber-700 text-[10px]">
                {labels.residual}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
