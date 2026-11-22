/**
 * Why L1 produces zeros and L2 does not. The point marked "no penalty" is the
 * best fit without a penalty; circles around it are lines of equal loss. The
 * penalty limits the weights to a region: a diamond for L1, a circle for L2.
 * The chosen weights are where the smallest loss circle touches the region.
 * Drawn for illustration (two weights, circular loss contours).
 */
const OLS = { x: 70, y: 12 }; // weights (w1, w2) in picture units, w2 up
const R = 45;

export default function RegularizationGeometry({
  l1Label = 'L1 (lasso): corner, w2 = 0',
  l2Label = 'L2 (ridge): both shrink',
  olsLabel = 'no penalty',
  chosenLabel = 'chosen weights',
  title = 'L1 and L2 constraint regions touching the loss contours',
}: {
  l1Label?: string;
  l2Label?: string;
  olsLabel?: string;
  chosenLabel?: string;
  title?: string;
}) {
  const PW = 230;
  const cx = 70;
  const cy = 125;
  const sx = (x: number) => cx + x;
  const sy = (y: number) => cy - y;
  const d = Math.hypot(OLS.x, OLS.y);
  const ridge = { x: (R * OLS.x) / d, y: (R * OLS.y) / d };
  const lassoR = Math.hypot(OLS.x - R, OLS.y);
  const ridgeR = d - R;
  const panels = [
    { label: l1Label, chosen: { x: R, y: 0 }, contour: lassoR },
    { label: l2Label, chosen: ridge, contour: ridgeR },
  ];
  return (
    <svg viewBox={`0 0 ${PW * 2 + 20} 240`} role="img" aria-label={title} className="h-auto w-full">
      {panels.map((p, i) => (
        <g key={p.label} transform={`translate(${i * (PW + 20)},0)`}>
          <rect x={0.5} y={0.5} width={PW - 1} height={239} rx={10} className="fill-surface stroke-ink-200" />
          <text x={PW / 2} y={18} textAnchor="middle" className="fill-ink-600 text-[10px] font-medium">
            {p.label}
          </text>
          <line x1={12} y1={cy} x2={PW - 12} y2={cy} className="stroke-ink-300" />
          <line x1={cx} y1={32} x2={cx} y2={226} className="stroke-ink-300" />
          <text x={PW - 14} y={cy - 4} textAnchor="end" className="fill-ink-500 text-[9px]">
            w1
          </text>
          <text x={cx + 4} y={42} className="fill-ink-500 text-[9px]">
            w2
          </text>
          <circle cx={sx(OLS.x)} cy={sy(OLS.y)} r={p.contour} fill="none" className="stroke-ink-400" strokeDasharray="3 3" />
          <circle cx={sx(OLS.x)} cy={sy(OLS.y)} r={p.contour + 22} fill="none" className="stroke-ink-300" strokeDasharray="3 3" />
          {i === 0 ? (
            <polygon
              points={`${sx(R)},${sy(0)} ${sx(0)},${sy(R)} ${sx(-R)},${sy(0)} ${sx(0)},${sy(-R)}`}
              className="fill-accent-100 stroke-accent-600"
              fillOpacity={0.7}
              strokeWidth={1.6}
            />
          ) : (
            <circle cx={cx} cy={cy} r={R} className="fill-accent-100 stroke-accent-600" fillOpacity={0.7} strokeWidth={1.6} />
          )}
          <circle cx={sx(OLS.x)} cy={sy(OLS.y)} r={3.5} className="fill-ink-800" />
          <text x={sx(OLS.x) + 7} y={sy(OLS.y) - 8} className="fill-ink-600 text-[9px]">
            {olsLabel}
          </text>
          <circle cx={sx(p.chosen.x)} cy={sy(p.chosen.y)} r={4.5} className="fill-accent-600" />
          <text x={sx(p.chosen.x) - 4} y={sy(p.chosen.y) + 18} textAnchor="middle" className="fill-accent-700 text-[9px] font-medium">
            {chosenLabel}
          </text>
        </g>
      ))}
    </svg>
  );
}
