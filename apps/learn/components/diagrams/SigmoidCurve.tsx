/**
 * The logistic (sigmoid) function with the 0.5 decision threshold and three
 * labelled points (logistic regression lesson). Illustrative weights from the
 * worked example: z = -3 + 0.5 x, so x = 4, 6 and 10 give z = -1, 0 and 2.
 */
const W = 480;
const H = 240;
const L = 48;
const R = 24;
const T = 26;
const B = 40;
const sx = (z: number) => L + ((z + 6) / 12) * (W - L - R);
const sy = (p: number) => H - B - p * (H - T - B);
const sig = (z: number) => 1 / (1 + Math.exp(-z));

const MARKS: { z: number; tag: string }[] = [
  { z: -1, tag: 'p = 0.27' },
  { z: 0, tag: 'p = 0.50' },
  { z: 2, tag: 'p = 0.88' },
];

export default function SigmoidCurve({
  labels = { x: 'Linear score z', y: 'Probability of the positive class', threshold: 'Threshold 0.5' },
}: {
  labels?: { x: string; y: string; threshold: string };
}) {
  const d = Array.from({ length: 121 }, (_, i) => {
    const z = -6 + (i / 120) * 12;
    return `${i ? 'L' : 'M'}${sx(z).toFixed(1)},${sy(sig(z)).toFixed(1)}`;
  }).join(' ');
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${labels.y} as a function of ${labels.x}: an S-shaped curve from 0 to 1`}
      className="h-auto w-full"
    >
      <line x1={L} y1={sy(0)} x2={W - R} y2={sy(0)} className="stroke-ink-300" />
      <line x1={L} y1={sy(1)} x2={W - R} y2={sy(1)} strokeDasharray="3 4" className="stroke-ink-200" />
      <line x1={L} y1={T} x2={L} y2={sy(0)} className="stroke-ink-300" />
      <line x1={L} y1={sy(0.5)} x2={W - R} y2={sy(0.5)} strokeDasharray="5 4" className="stroke-amber-500" />
      <text x={W - R} y={sy(0.5) - 6} textAnchor="end" className="fill-amber-700 text-[10px]">
        {labels.threshold}
      </text>
      <text x={L - 8} y={sy(1) + 3} textAnchor="end" className="fill-ink-500 text-[10px]">
        1
      </text>
      <text x={L - 8} y={sy(0) + 3} textAnchor="end" className="fill-ink-500 text-[10px]">
        0
      </text>
      <path d={d} fill="none" strokeWidth={2.5} className="stroke-accent-600" />
      {MARKS.map((m) => (
        <g key={m.z}>
          <circle cx={sx(m.z)} cy={sy(sig(m.z))} r={4.5} className="fill-ink-800" />
          <text
            x={sx(m.z) + (m.z < 1 ? 8 : -8)}
            y={sy(sig(m.z)) + (m.z < 1 ? 16 : 14)}
            textAnchor={m.z < 1 ? 'start' : 'end'}
            className="fill-ink-700 text-[10px] font-medium"
          >
            z = {m.z}: {m.tag}
          </text>
        </g>
      ))}
      <text x={(L + W - R) / 2} y={H - 10} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {labels.x}
      </text>
      <text x={L + 6} y={T - 10} className="fill-ink-500 text-[11px]">
        {labels.y}
      </text>
    </svg>
  );
}
