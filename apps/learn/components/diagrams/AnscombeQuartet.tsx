/**
 * Four small datasets with the same mean, variance, correlation and fitted
 * line but very different shapes (Anscombe, 1973). The data are the four
 * published sets of 11 points each.
 */
const X123 = [10, 8, 13, 9, 11, 14, 6, 4, 12, 7, 5];
const SETS: { x: number[]; y: number[] }[] = [
  { x: X123, y: [8.04, 6.95, 7.58, 8.81, 8.33, 9.96, 7.24, 4.26, 10.84, 4.82, 5.68] },
  { x: X123, y: [9.14, 8.14, 8.74, 8.77, 9.26, 8.1, 6.13, 3.1, 9.13, 7.26, 4.74] },
  { x: X123, y: [7.46, 6.77, 12.74, 7.11, 7.81, 8.84, 6.08, 5.39, 8.15, 6.42, 5.73] },
  { x: [8, 8, 8, 8, 8, 8, 8, 19, 8, 8, 8], y: [6.58, 5.76, 7.71, 8.84, 8.47, 7.04, 5.25, 12.5, 5.56, 7.91, 6.89] },
];

const PW = 132;
const PH = 112;
const PAD = 14;
const sx = (x: number) => PAD + ((x - 3) / 17) * (PW - 2 * PAD);
const sy = (y: number) => PH - PAD - ((y - 2) / 11.5) * (PH - 2 * PAD - 10);
// Every set has the same fitted line: y = 3.00 + 0.50 x.
const line = (x: number) => 3 + 0.5 * x;

export default function AnscombeQuartet({
  caption = 'Same mean, variance, correlation (0.82) and line in all four',
  names = ['I: a line with noise', 'II: a curve', 'III: one outlier', 'IV: one lever point'],
}: {
  caption?: string;
  names?: string[];
}) {
  return (
    <svg
      viewBox={`0 0 ${PW * 4 + 30} ${PH + 40}`}
      role="img"
      aria-label={`${caption}. ${names.join('; ')}`}
      className="h-auto w-full"
    >
      {SETS.map((s, i) => (
        <g key={i} transform={`translate(${i * (PW + 10)},0)`}>
          <rect x={0.5} y={0.5} width={PW - 1} height={PH - 1} rx={10} className="fill-surface stroke-ink-200" />
          <line x1={sx(3)} y1={sy(line(3))} x2={sx(20)} y2={sy(line(20))} className="stroke-accent-600" strokeWidth={1.6} />
          {s.x.map((x, j) => (
            <circle key={j} cx={sx(x)} cy={sy(s.y[j])} r={3} className="fill-ink-800" />
          ))}
          <text x={PW / 2} y={PH + 14} textAnchor="middle" className="fill-ink-600 text-[10px] font-medium">
            {names[i]}
          </text>
        </g>
      ))}
      <text x={(PW * 4 + 30) / 2} y={PH + 34} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {caption}
      </text>
    </svg>
  );
}
