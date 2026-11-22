/**
 * Where three search strategies place nine trials over two hyperparameters.
 * Only the horizontal one matters (the shaded band is where scores are good).
 * Grid tries 3 distinct values of it; random tries 9; Bayesian concentrates
 * later trials where earlier ones scored well. Illustrative placement.
 *
 *   <SearchStrategy variant="grid" /> | "random" | "bayesian"
 */
type Variant = 'grid' | 'random' | 'bayesian';

const POINTS: Record<Variant, Array<[number, number]>> = {
  grid: [
    [0.17, 0.17], [0.17, 0.5], [0.17, 0.83],
    [0.5, 0.17], [0.5, 0.5], [0.5, 0.83],
    [0.83, 0.17], [0.83, 0.5], [0.83, 0.83],
  ],
  random: [
    [0.08, 0.62], [0.21, 0.15], [0.33, 0.8], [0.44, 0.35], [0.52, 0.9],
    [0.63, 0.22], [0.71, 0.58], [0.82, 0.08], [0.93, 0.7],
  ],
  bayesian: [
    [0.12, 0.3], [0.88, 0.7], [0.5, 0.5], [0.58, 0.2], [0.62, 0.78],
    [0.66, 0.4], [0.6, 0.62], [0.64, 0.12], [0.68, 0.9],
  ],
};

const S = 200;
const L = 40;
const T = 16;

export default function SearchStrategy({
  variant = 'random',
  xLabel = 'Important hyperparameter',
  yLabel = 'Unimportant one',
  goodLabel = 'Good scores',
}: {
  variant?: Variant;
  xLabel?: string;
  yLabel?: string;
  goodLabel?: string;
}) {
  const pts = POINTS[variant];
  return (
    <svg viewBox={`0 0 ${L + S + 20} ${T + S + 40}`} role="img" aria-label={`${variant}: ${xLabel} / ${yLabel}`} className="h-auto w-full max-w-sm">
      <rect x={L} y={T} width={S} height={S} fill="none" className="stroke-ink-300" />
      <rect x={L + 0.55 * S} y={T} width={0.2 * S} height={S} className="fill-accent-100" />
      <text x={L + 0.65 * S} y={T + 12} textAnchor="middle" className="fill-accent-700 text-[9px]">
        {goodLabel}
      </text>
      {pts.map(([x, y], i) => (
        <g key={i}>
          <circle cx={L + x * S} cy={T + y * S} r={4.5} className="fill-accent-600" />
          <line x1={L + x * S} y1={T + S} x2={L + x * S} y2={T + S + 6} className="stroke-accent-600" />
        </g>
      ))}
      <text x={L + S / 2} y={T + S + 28} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {xLabel}
      </text>
      <text x={12} y={T + S / 2} textAnchor="middle" transform={`rotate(-90 12 ${T + S / 2})`} className="fill-ink-500 text-[10px]">
        {yLabel}
      </text>
    </svg>
  );
}
