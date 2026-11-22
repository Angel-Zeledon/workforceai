/**
 * The same noisy points fitted three ways: too simple (underfit), about
 * right, and too flexible (overfit). Used by the overfitting lesson.
 */
const PTS: [number, number][] = [
  [0.04, 0.3],
  [0.12, 0.52],
  [0.2, 0.58],
  [0.28, 0.78],
  [0.36, 0.7],
  [0.44, 0.86],
  [0.52, 0.74],
  [0.6, 0.8],
  [0.68, 0.6],
  [0.76, 0.62],
  [0.84, 0.38],
  [0.92, 0.36],
];

const PW = 150;
const PH = 124;
const PAD = 12;

const sx = (x: number) => PAD + x * (PW - 2 * PAD);
const sy = (y: number) => PH - PAD - y * (PH - 2 * PAD - 16);

function curve(f: (x: number) => number): string {
  const out: string[] = [];
  for (let i = 0; i <= 90; i++) {
    const x = 0.02 + (i / 90) * 0.92;
    const y = Math.max(-0.05, Math.min(1.08, f(x)));
    out.push(`${i ? 'L' : 'M'}${sx(x).toFixed(1)},${sy(y).toFixed(1)}`);
  }
  return out.join(' ');
}

/** Passes through every point and wiggles between them: zero training error. */
function memorise(x: number): number {
  if (x <= PTS[0][0]) return PTS[0][1];
  for (let i = 1; i < PTS.length; i++) {
    const [x0, y0] = PTS[i - 1];
    const [x1, y1] = PTS[i];
    if (x <= x1) {
      const t = (x - x0) / (x1 - x0);
      return y0 + (y1 - y0) * t + Math.sin(t * Math.PI) * (i % 2 ? 0.13 : -0.13);
    }
  }
  return PTS[PTS.length - 1][1];
}

const FITS: ((x: number) => number)[] = [() => 0.6, (x) => 0.3 + 2.0 * x - 2.15 * x * x, memorise];

export default function FitComparison({
  labels = ['Underfit: too simple', 'Good fit', 'Overfit: memorises noise'],
}: {
  labels?: string[];
}) {
  return (
    <svg viewBox={`0 0 ${PW * 3 + 20} ${PH}`} role="img" aria-label={labels.join(', ')} className="h-auto w-full">
      {FITS.map((f, i) => (
        <g key={labels[i]} transform={`translate(${i * (PW + 10)},0)`}>
          <rect x={0.5} y={0.5} width={PW - 1} height={PH - 1} rx={10} className="fill-surface stroke-ink-200" />
          <text
            x={PW / 2}
            y={17}
            textAnchor="middle"
            className={`text-[10px] font-medium ${i === 1 ? 'fill-accent-700' : 'fill-ink-600'}`}
          >
            {labels[i]}
          </text>
          <path d={curve(f)} fill="none" strokeWidth={2} className={i === 1 ? 'stroke-accent-600' : 'stroke-ink-400'} />
          {PTS.map(([x, y]) => (
            <circle key={x} cx={sx(x)} cy={sy(y)} r={2.6} className="fill-ink-800" />
          ))}
        </g>
      ))}
    </svg>
  );
}
