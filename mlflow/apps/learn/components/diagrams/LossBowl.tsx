/**
 * Gradient descent on a loss bowl, with three learning rates. The numbers are
 * the real steps of the worked example in the loss-functions lesson
 * (model y = w * x on x = 1, 2, 3 and y = 2, 4, 6; the best w is 2):
 *   0.05 -> slow, 0.1 -> fast, 0.25 -> overshoots further each time.
 */
const LOSS = (w: number) => (14 / 3) * (w - 2) * (w - 2);
const PATHS: number[][] = [
  [0, 0.9333, 1.4311, 1.6966, 1.8382],
  [0, 1.8667, 1.9911, 1.9994],
  [0, 4.6667, -1.5556, 6.7407],
];

const PW = 150;
const PH = 150;
const WMIN = -3;
const WMAX = 7;
const LMAX = 110;
const sx = (w: number) => 10 + ((w - WMIN) / (WMAX - WMIN)) * (PW - 20);
const sy = (l: number) => PH - 22 - (Math.min(l, LMAX) / LMAX) * (PH - 52);

function bowl(): string {
  const pts: string[] = [];
  for (let i = 0; i <= 60; i++) {
    const w = WMIN + (i / 60) * (WMAX - WMIN);
    pts.push(`${i ? 'L' : 'M'}${sx(w).toFixed(1)},${sy(LOSS(w)).toFixed(1)}`);
  }
  return pts.join(' ');
}

export default function LossBowl({
  labels = ['Too small: slow', 'About right', 'Too big: overshoots'],
  rates = ['0.05', '0.1', '0.25'],
  rateWord = 'learning rate',
  title = 'Gradient descent with three learning rates',
}: {
  labels?: string[];
  rates?: string[];
  rateWord?: string;
  title?: string;
}) {
  return (
    <svg viewBox={`0 0 ${PW * 3 + 20} ${PH}`} role="img" aria-label={title} className="h-auto w-full">
      {PATHS.map((path, i) => (
        <g key={labels[i]} transform={`translate(${i * (PW + 10)},0)`}>
          <rect x={0.5} y={0.5} width={PW - 1} height={PH - 1} rx={10} className="fill-surface stroke-ink-200" />
          <text x={PW / 2} y={16} textAnchor="middle" className={`text-[10px] font-medium ${i === 1 ? 'fill-accent-700' : 'fill-ink-600'}`}>
            {labels[i]}
          </text>
          <text x={PW / 2} y={29} textAnchor="middle" className="fill-ink-500 text-[9px]">
            {rateWord} {rates[i]}
          </text>
          <path d={bowl()} fill="none" strokeWidth={1.8} className="stroke-ink-400" />
          <polyline
            points={path.map((w) => `${sx(w).toFixed(1)},${sy(LOSS(w)).toFixed(1)}`).join(' ')}
            fill="none"
            strokeWidth={1.4}
            className="stroke-accent-600"
          />
          {path.map((w, k) => (
            <circle key={k} cx={sx(w)} cy={sy(LOSS(w))} r={k === 0 ? 4 : 3} className={k === 0 ? 'fill-ink-800' : 'fill-accent-500'} />
          ))}
          <text x={sx(2)} y={PH - 8} textAnchor="middle" className="fill-ink-500 text-[9px]">
            w
          </text>
        </g>
      ))}
    </svg>
  );
}
