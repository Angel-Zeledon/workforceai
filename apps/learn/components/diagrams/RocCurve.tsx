/**
 * A ROC curve drawn from (false positive rate, true positive rate) points,
 * with the chance diagonal. Defaults to the eight-example ranking in the
 * ROC lesson (AUC = 13/16).
 */
const S = 240;
const L = 56;
const T = 20;

const px = (x: number) => L + x * S;
const py = (y: number) => T + (1 - y) * S;

export default function RocCurve({
  points = [
    [0, 0],
    [0, 0.25],
    [0, 0.5],
    [0.25, 0.5],
    [0.25, 0.75],
    [0.5, 0.75],
    [0.5, 1],
    [0.75, 1],
    [1, 1],
  ],
  xLabel = 'False positive rate',
  yLabel = 'True positive rate',
  curveLabel = 'Model',
  chanceLabel = 'Chance',
  areaLabel = 'Area = AUC',
}: {
  points?: Array<[number, number]>;
  xLabel?: string;
  yLabel?: string;
  curveLabel?: string;
  chanceLabel?: string;
  areaLabel?: string;
}) {
  const d = points.map(([x, y], i) => `${i ? 'L' : 'M'}${px(x)},${py(y)}`).join(' ');
  const area = `${d} L${px(1)},${py(0)} L${px(0)},${py(0)} Z`;
  return (
    <svg viewBox={`0 0 ${L + S + 130} ${T + S + 44}`} role="img" aria-label={`${curveLabel}, ${chanceLabel}`} className="h-auto w-full max-w-xl">
      <path d={area} className="fill-accent-100" />
      <rect x={L} y={T} width={S} height={S} fill="none" className="stroke-ink-300" />
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <text x={px(v)} y={T + S + 14} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {v}
          </text>
          <text x={L - 6} y={py(v) + 3} textAnchor="end" className="fill-ink-500 text-[10px]">
            {v}
          </text>
        </g>
      ))}
      <line x1={px(0)} y1={py(0)} x2={px(1)} y2={py(1)} strokeDasharray="4 4" className="stroke-ink-400" />
      <path d={d} fill="none" strokeWidth={2.5} className="stroke-accent-600" />
      {points.map(([x, y], i) => (
        <circle key={i} cx={px(x)} cy={py(y)} r={3} className="fill-accent-600" />
      ))}
      <text x={L + S / 2} y={T + S + 34} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {xLabel}
      </text>
      <text x={14} y={T + S / 2} textAnchor="middle" transform={`rotate(-90 14 ${T + S / 2})`} className="fill-ink-500 text-[11px]">
        {yLabel}
      </text>
      <text x={L + S + 10} y={py(0.8)} className="fill-accent-700 text-[11px] font-medium">
        {curveLabel}
      </text>
      <text x={L + S + 10} y={py(0.55)} className="fill-ink-500 text-[10px]">
        {chanceLabel}
      </text>
      <text x={px(0.52)} y={py(0.2)} className="fill-accent-700 text-[10px]">
        {areaLabel}
      </text>
    </svg>
  );
}
