/**
 * Five points, the least-squares line through them and the residuals
 * (vertical gaps). The numbers match the worked example in the regression
 * lesson: price = -1.17 + 4.99 * carat.
 */
const PTS: [number, number][] = [
  [0.5, 1.2],
  [0.7, 2.4],
  [1.0, 4.2],
  [1.2, 4.4],
  [1.5, 6.4],
];
const SLOPE = 4.9873;
const INTERCEPT = -1.1675;

export default function RegressionResiduals({
  xLabel = 'carat',
  yLabel = 'price (thousands)',
  lineLabel = 'fitted line',
  residualLabel = 'residual = actual - predicted',
  title = 'A fitted line and its residuals',
}: {
  xLabel?: string;
  yLabel?: string;
  lineLabel?: string;
  residualLabel?: string;
  title?: string;
}) {
  const x0 = 50;
  const x1 = 440;
  const yTop = 20;
  const yBot = 200;
  const sx = (x: number) => x0 + ((x - 0.3) / 1.4) * (x1 - x0);
  const sy = (y: number) => yBot - ((y - 0) / 7) * (yBot - yTop);
  const f = (x: number) => INTERCEPT + SLOPE * x;
  return (
    <svg viewBox="0 0 480 240" role="img" aria-label={title} className="h-auto w-full">
      <line x1={x0} y1={yBot} x2={x1} y2={yBot} className="stroke-ink-300" />
      <line x1={x0} y1={yTop} x2={x0} y2={yBot} className="stroke-ink-300" />
      <line x1={sx(0.35)} y1={sy(f(0.35))} x2={sx(1.6)} y2={sy(f(1.6))} className="stroke-accent-600" strokeWidth={2} />
      {PTS.map(([x, y]) => (
        <g key={x}>
          <line x1={sx(x)} y1={sy(y)} x2={sx(x)} y2={sy(f(x))} className="stroke-ink-500" strokeDasharray="3 2" strokeWidth={1.5} />
          <circle cx={sx(x)} cy={sy(y)} r={4} className="fill-ink-800" />
        </g>
      ))}
      <text x={x1} y={yBot + 16} textAnchor="end" className="fill-ink-500 text-[10px]">
        {xLabel}
      </text>
      <text x={x0 + 4} y={yTop + 2} className="fill-ink-500 text-[10px]">
        {yLabel}
      </text>
      <text x={sx(1.35)} y={sy(f(1.35)) + 22} className="fill-accent-700 text-[10px] font-medium">
        {lineLabel}
      </text>
      <g transform={`translate(${x0 + 14},${yTop + 14})`}>
        <line x1={0} y1={0} x2={0} y2={14} className="stroke-ink-500" strokeDasharray="3 2" strokeWidth={1.5} />
        <text x={8} y={11} className="fill-ink-600 text-[10px]">
          {residualLabel}
        </text>
      </g>
    </svg>
  );
}
