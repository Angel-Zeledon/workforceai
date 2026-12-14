/**
 * Two groups, two rates. Uses the numbers of the fairness lesson's worked
 * example: selection rate 47.5% vs 28.0%, true positive rate 80% vs 60%.
 * Labels are props for translations.
 */
export default function FairnessGroups({
  groupA = 'Group A',
  groupB = 'Group B',
  metrics = [
    { label: 'Selection rate', a: 0.475, b: 0.28 },
    { label: 'True positive rate', a: 0.8, b: 0.6 },
    { label: 'False positive rate', a: 0.15, b: 0.143 },
  ],
}: {
  groupA?: string;
  groupB?: string;
  metrics?: { label: string; a: number; b: number }[];
}) {
  const X0 = 50;
  const X1 = 470;
  const Y1 = 190;
  const Y0 = 36;
  const y = (v: number) => Y1 - v * (Y1 - Y0);
  const slot = (X1 - X0) / metrics.length;
  const bw = 40;
  const pct = (v: number) => `${(v * 100).toFixed(Math.round(v * 1000) % 10 === 0 ? 0 : 1)}%`;
  return (
    <svg viewBox="0 0 480 232" role="img" aria-label={`${groupA}, ${groupB}: ${metrics.map((m) => m.label).join(', ')}`} className="h-auto w-full">
      <line x1={X0} y1={Y1} x2={X1} y2={Y1} className="stroke-ink-300" />
      <line x1={X0} y1={Y0} x2={X0} y2={Y1} className="stroke-ink-300" />
      {[0, 0.5, 1].map((t) => (
        <g key={t}>
          <line x1={X0 - 3} y1={y(t)} x2={X0} y2={y(t)} className="stroke-ink-300" />
          <text x={X0 - 6} y={y(t) + 3} textAnchor="end" className="fill-ink-500 text-[9px]">
            {t * 100}%
          </text>
        </g>
      ))}
      {metrics.map((m, i) => {
        const cx = X0 + slot * i + slot / 2;
        return (
          <g key={m.label}>
            <rect x={cx - bw - 2} y={y(m.a)} width={bw} height={Y1 - y(m.a)} className="fill-ink-400" />
            <rect x={cx + 2} y={y(m.b)} width={bw} height={Y1 - y(m.b)} className="fill-accent-500" />
            <text x={cx - bw / 2 - 2} y={y(m.a) - 4} textAnchor="middle" className="fill-ink-700 text-[10px]">
              {pct(m.a)}
            </text>
            <text x={cx + bw / 2 + 2} y={y(m.b) - 4} textAnchor="middle" className="fill-ink-700 text-[10px]">
              {pct(m.b)}
            </text>
            <text x={cx} y={Y1 + 16} textAnchor="middle" className="fill-ink-600 text-[10.5px]">
              {m.label}
            </text>
          </g>
        );
      })}
      <rect x={X0 + 6} y={8} width={10} height={10} className="fill-ink-400" />
      <text x={X0 + 20} y={17} className="fill-ink-600 text-[10px]">
        {groupA}
      </text>
      <rect x={X0 + 100} y={8} width={10} height={10} className="fill-accent-500" />
      <text x={X0 + 114} y={17} className="fill-ink-600 text-[10px]">
        {groupB}
      </text>
    </svg>
  );
}
