/**
 * Individual conditional expectation (ICE) lines for one feature, and their
 * average (the partial dependence curve). Rows differ in slope because the
 * feature interacts with another one, so the average hides two behaviours.
 * The lightly drawn zone at the right marks sparse data where the curve is
 * an extrapolation. Illustrative.
 */
const W = 480;
const H = 240;
const X0 = 48;
const X1 = 462;
const Y0 = 20;
const Y1 = 196;

const px = (u: number) => X0 + u * (X1 - X0);
const py = (v: number) => Y1 - ((v - 0) / 1) * (Y1 - Y0);

/** Group A rows rise steeply, group B rows stay flat (an interaction). */
const ICE = [
  (u: number) => 0.2 + 0.7 * u,
  (u: number) => 0.28 + 0.6 * u,
  (u: number) => 0.12 + 0.75 * u,
  (u: number) => 0.4 + 0.05 * u,
  (u: number) => 0.34 + 0.08 * u,
  (u: number) => 0.46 + 0.03 * u,
];
const PD = (u: number) => ICE.reduce((a, f) => a + f(u), 0) / ICE.length;
const SPARSE_FROM = 0.82;

function path(f: (u: number) => number): string {
  const pts: string[] = [];
  for (let i = 0; i <= 40; i++) {
    const u = i / 40;
    pts.push(`${i ? 'L' : 'M'}${px(u).toFixed(1)},${py(f(u)).toFixed(1)}`);
  }
  return pts.join(' ');
}

export default function PartialDependence({
  xLabel = 'Feature value',
  yLabel = 'Prediction',
  iceLabel = 'One line per row (ICE)',
  averageLabel = 'Average (partial dependence)',
  sparseLabel = 'Few rows here',
}: {
  xLabel?: string;
  yLabel?: string;
  iceLabel?: string;
  averageLabel?: string;
  sparseLabel?: string;
}) {
  const midY = (Y0 + Y1) / 2;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${iceLabel}; ${averageLabel}`} className="h-auto w-full">
      <rect x={px(SPARSE_FROM)} y={Y0} width={X1 - px(SPARSE_FROM)} height={Y1 - Y0} className="fill-ink-100" />
      <text x={(px(SPARSE_FROM) + X1) / 2} y={Y0 + 12} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {sparseLabel}
      </text>
      <line x1={X0} y1={Y1} x2={X1} y2={Y1} className="stroke-ink-300" />
      <line x1={X0} y1={Y0} x2={X0} y2={Y1} className="stroke-ink-300" />
      <text x={(X0 + X1) / 2} y={H - 22} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {xLabel}
      </text>
      <text x={14} y={midY} textAnchor="middle" transform={`rotate(-90 14 ${midY})`} className="fill-ink-500 text-[11px]">
        {yLabel}
      </text>
      {ICE.map((f, i) => (
        <path key={i} d={path(f)} fill="none" strokeWidth={1.5} className="stroke-ink-300" />
      ))}
      <path d={path(PD)} fill="none" strokeWidth={3} className="stroke-accent-600" />
      <g transform={`translate(${X0},${H - 10})`} className="text-[10px]">
        <line x1={0} y1={-3} x2={16} y2={-3} strokeWidth={1.5} className="stroke-ink-300" />
        <text x={21} className="fill-ink-600">
          {iceLabel}
        </text>
        <line x1={170} y1={-3} x2={186} y2={-3} strokeWidth={3} className="stroke-accent-600" />
        <text x={191} className="fill-ink-600">
          {averageLabel}
        </text>
      </g>
    </svg>
  );
}
