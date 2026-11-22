/**
 * Gradient boosting on four points: the starting guess, then the prediction
 * after one and after two small trees. Numbers match the worked example
 * (learning rate 0.5): F0 = 16; F1 = 13.5 / 18.5; F2 = 12.25 / 19.75.
 */
const PTS: [number, number][] = [
  [1, 10],
  [2, 12],
  [3, 20],
  [4, 22],
];
const STAGES: { title: string; f: number[]; mse: string }[] = [
  { title: 'Start: the mean', f: [16, 16, 16, 16], mse: 'MSE 26' },
  { title: 'After tree 1', f: [13.5, 13.5, 18.5, 18.5], mse: 'MSE 7.25' },
  { title: 'After tree 2', f: [12.25, 12.25, 19.75, 19.75], mse: 'MSE 2.56' },
];

const PW = 150;
const PH = 150;
const sx = (x: number) => 14 + ((x - 0.5) / 4) * (PW - 28);
const sy = (y: number) => PH - 26 - ((y - 8) / 16) * (PH - 66);

export default function BoostingStages({ titles }: { titles?: string[] }) {
  return (
    <svg
      viewBox={`0 0 ${PW * 3 + 20} ${PH}`}
      role="img"
      aria-label="Four points and three predictions: a flat line at the mean, then a two-step staircase that moves closer to the points after each tree"
      className="h-auto w-full"
    >
      {STAGES.map((s, i) => (
        <g key={s.title} transform={`translate(${i * (PW + 10)},0)`}>
          <rect x={0.5} y={0.5} width={PW - 1} height={PH - 1} rx={10} className="fill-surface stroke-ink-200" />
          <text x={PW / 2} y={17} textAnchor="middle" className={`text-[10px] font-medium ${i === 2 ? 'fill-accent-700' : 'fill-ink-600'}`}>
            {titles?.[i] ?? s.title}
          </text>
          {[0, 2].map((j) => (
            <line
              key={j}
              x1={sx(PTS[j][0] - 0.4)}
              y1={sy(s.f[j])}
              x2={sx(PTS[j + 1][0] + 0.4)}
              y2={sy(s.f[j + 1])}
              strokeWidth={2.5}
              className="stroke-accent-600"
            />
          ))}
          {PTS.map(([x, y], j) => (
            <g key={x}>
              <line x1={sx(x)} y1={sy(y)} x2={sx(x)} y2={sy(s.f[j])} strokeWidth={1.5} className="stroke-amber-500" />
              <circle cx={sx(x)} cy={sy(y)} r={3.6} className="fill-ink-800" />
            </g>
          ))}
          <text x={PW / 2} y={PH - 8} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {s.mse}
          </text>
        </g>
      ))}
    </svg>
  );
}
