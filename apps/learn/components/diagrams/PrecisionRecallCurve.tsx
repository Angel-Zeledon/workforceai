/**
 * A precision-recall curve through labelled operating points, plus the
 * no-skill line at the share of positives. Defaults to the fraud example in
 * the precision-recall lesson (50 positives in 1,000 rows).
 */
const S = 240;
const L = 56;
const T = 20;

const px = (x: number) => L + x * S;
const py = (y: number) => T + (1 - y) * S;

export default function PrecisionRecallCurve({
  points = [
    { recall: 0.3, precision: 0.9375, label: '0.9' },
    { recall: 0.6, precision: 0.75, label: '0.7' },
    { recall: 0.8, precision: 0.5, label: '0.5' },
    { recall: 0.9, precision: 0.2727, label: '0.3' },
  ],
  baseline = 0.05,
  xLabel = 'Recall',
  yLabel = 'Precision',
  baselineLabel = 'No skill (share of positives)',
  thresholdLabel = 'threshold',
}: {
  points?: Array<{ recall: number; precision: number; label: string }>;
  baseline?: number;
  xLabel?: string;
  yLabel?: string;
  baselineLabel?: string;
  thresholdLabel?: string;
}) {
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${px(p.recall)},${py(p.precision)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${L + S + 150} ${T + S + 44}`} role="img" aria-label={`${yLabel} / ${xLabel}`} className="h-auto w-full max-w-xl">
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
      <line x1={px(0)} y1={py(baseline)} x2={px(1)} y2={py(baseline)} strokeDasharray="4 4" className="stroke-ink-400" />
      <text x={px(1) - 4} y={py(baseline) - 6} textAnchor="end" className="fill-ink-500 text-[10px]">
        {baselineLabel}
      </text>
      <path d={d} fill="none" strokeWidth={2.5} className="stroke-accent-600" />
      {points.map((p) => (
        <g key={p.label}>
          <circle cx={px(p.recall)} cy={py(p.precision)} r={4} className="fill-accent-600" />
          <text x={px(p.recall) + 7} y={py(p.precision) - 7} className="fill-ink-700 text-[10px]">
            {thresholdLabel} {p.label}
          </text>
        </g>
      ))}
      <text x={L + S / 2} y={T + S + 34} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {xLabel}
      </text>
      <text x={14} y={T + S / 2} textAnchor="middle" transform={`rotate(-90 14 ${T + S / 2})`} className="fill-ink-500 text-[11px]">
        {yLabel}
      </text>
    </svg>
  );
}
