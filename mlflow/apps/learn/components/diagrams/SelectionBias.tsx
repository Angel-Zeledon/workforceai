/**
 * The best validation score among n equally good candidates rises with n,
 * while the true quality stays flat. Curve: true + sigma * E[max of n
 * standard normals] (0, 0.564, 1.163, 1.539, 1.867, 2.249, 2.508 for
 * n = 1, 2, 5, 10, 20, 50, 100), with true = 0.80 and sigma = 0.02.
 */
const W = 480;
const H = 260;
const X0 = 56;
const X1 = 456;
const Y0 = 24;
const Y1 = 208;
const NS = [1, 2, 5, 10, 20, 50, 100];
const EMAX = [0, 0.564, 1.163, 1.539, 1.867, 2.249, 2.508];
const TRUE = 0.8;
const SIGMA = 0.02;
const LO = 0.78;
const HI = 0.86;

const px = (n: number) => X0 + (Math.log10(n) / 2) * (X1 - X0);
const py = (v: number) => Y1 - ((v - LO) / (HI - LO)) * (Y1 - Y0);

export default function SelectionBias({
  xLabel = 'Number of candidates tried (log scale)',
  yLabel = 'Score',
  bestLabel = 'Best validation score found',
  trueLabel = 'True quality of every candidate',
  gapLabel = 'Optimism',
}: {
  xLabel?: string;
  yLabel?: string;
  bestLabel?: string;
  trueLabel?: string;
  gapLabel?: string;
}) {
  const best = NS.map((n, i) => [n, TRUE + SIGMA * EMAX[i]] as const);
  const d = best.map(([n, v], i) => `${i ? 'L' : 'M'}${px(n).toFixed(1)},${py(v).toFixed(1)}`).join(' ');
  const area = `${d} L${px(100)},${py(TRUE)} L${px(1)},${py(TRUE)} Z`;
  const midY = (Y0 + Y1) / 2;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${bestLabel}, ${trueLabel}`} className="h-auto w-full">
      <path d={area} className="fill-amber-100" />
      <line x1={X0} y1={Y1} x2={X1} y2={Y1} className="stroke-ink-300" />
      <line x1={X0} y1={Y0} x2={X0} y2={Y1} className="stroke-ink-300" />
      {[0.8, 0.82, 0.84, 0.86].map((v) => (
        <text key={v} x={X0 - 6} y={py(v) + 3} textAnchor="end" className="fill-ink-500 text-[10px]">
          {v.toFixed(2)}
        </text>
      ))}
      {[1, 10, 100].map((n) => (
        <text key={n} x={px(n)} y={Y1 + 16} textAnchor="middle" className="fill-ink-500 text-[10px]">
          {n}
        </text>
      ))}
      <text x={(X0 + X1) / 2} y={H - 8} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {xLabel}
      </text>
      <text x={14} y={midY} textAnchor="middle" transform={`rotate(-90 14 ${midY})`} className="fill-ink-500 text-[11px]">
        {yLabel}
      </text>
      <line x1={X0} y1={py(TRUE)} x2={X1} y2={py(TRUE)} strokeWidth={2} strokeDasharray="5 3" className="stroke-ink-400" />
      <path d={d} fill="none" strokeWidth={2.5} className="stroke-accent-600" />
      {best.map(([n, v]) => (
        <circle key={n} cx={px(n)} cy={py(v)} r={3.5} className="fill-accent-600" />
      ))}
      <text x={px(2)} y={py(best[6][1]) - 2} className="fill-accent-700 text-[10px] font-medium">
        {bestLabel}
      </text>
      <text x={px(2)} y={py(TRUE) + 15} className="fill-ink-500 text-[10px]">
        {trueLabel}
      </text>
      <text x={px(40)} y={(py(TRUE) + py(best[5][1])) / 2 + 6} textAnchor="middle" className="fill-amber-700 text-[10px]">
        {gapLabel}
      </text>
    </svg>
  );
}
