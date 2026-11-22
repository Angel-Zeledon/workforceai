/**
 * Boosting: three rounds on the same eight points. A point the current
 * model gets wrong is drawn larger (heavier) in the next round. Used by
 * "Boosting". The correct/wrong flags are illustrative.
 */
const PTS: Array<{ x: number; y: number; pos: boolean }> = [
  { x: 14, y: 20, pos: true },
  { x: 32, y: 52, pos: true },
  { x: 50, y: 30, pos: true },
  { x: 24, y: 74, pos: true },
  { x: 74, y: 70, pos: false },
  { x: 90, y: 38, pos: false },
  { x: 66, y: 90, pos: false },
  { x: 40, y: 62, pos: false },
];
// Per round: radius of each point, whether it is misclassified, and the cut.
const ROUNDS = [
  { r: [5, 5, 5, 5, 5, 5, 5, 5], wrong: [0, 0, 0, 0, 0, 0, 0, 1], cut: 56 },
  { r: [4, 4, 4, 4, 5, 5, 5, 9], wrong: [0, 1, 0, 0, 0, 0, 0, 0], cut: 44 },
  { r: [4, 8, 4, 4, 4, 4, 4, 6], wrong: [0, 0, 0, 0, 0, 1, 0, 0], cut: 62 },
];

export default function BoostingSequence({
  roundLabel = 'Round',
  wrongLabel = 'Misclassified: its weight goes up',
  rightLabel = 'Correct',
}: {
  roundLabel?: string;
  wrongLabel?: string;
  rightLabel?: string;
}) {
  const PW = 140;
  return (
    <svg viewBox="0 0 480 190" role="img" aria-label={`${roundLabel} 1, 2, 3: ${wrongLabel}`} className="h-auto w-full">
      {ROUNDS.map((rd, k) => {
        const ox = 12 + k * (PW + 14);
        return (
          <g key={k} transform={`translate(${ox},28)`}>
            <text x={0} y={-10} className="fill-ink-700 text-[11px] font-medium">
              {`${roundLabel} ${k + 1}`}
            </text>
            <rect x={0} y={0} width={PW} height={110} rx={4} className="fill-white stroke-ink-200" />
            <line x1={rd.cut} y1={0} x2={rd.cut} y2={110} strokeDasharray="4 3" className="stroke-ink-500" />
            {PTS.map((p, i) => (
              <circle
                key={i}
                cx={p.x * 1.4 + 4}
                cy={p.y + 6}
                r={rd.r[i]}
                strokeWidth={rd.wrong[i] ? 2 : 1}
                className={`${p.pos ? 'fill-accent-500' : 'fill-amber-500'} ${rd.wrong[i] ? 'stroke-ink-900' : 'stroke-white'}`}
              />
            ))}
          </g>
        );
      })}
      <circle cx={16} cy={170} r={5} strokeWidth={2} className="fill-ink-200 stroke-ink-900" />
      <text x={26} y={174} className="fill-ink-500 text-[10px]">
        {wrongLabel}
      </text>
      <circle cx={260} cy={170} r={4} className="fill-ink-200 stroke-white" />
      <text x={270} y={174} className="fill-ink-500 text-[10px]">
        {rightLabel}
      </text>
    </svg>
  );
}
