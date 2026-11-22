/**
 * Ten equal-share buckets of a reference window against the same buckets in
 * the current window. The drift lesson's worked example uses exactly these
 * numbers (PSI = 0.146). Labels are props for translations.
 */
const REF = [0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1];
const CUR = [0.04, 0.06, 0.07, 0.08, 0.09, 0.11, 0.12, 0.13, 0.14, 0.16];

export default function PsiShift({
  refLabel = 'Reference',
  curLabel = 'Current',
  xLabel = 'Buckets of one feature, low to high (each holds 10% of the reference)',
  yLabel = 'Share of rows',
}: {
  refLabel?: string;
  curLabel?: string;
  xLabel?: string;
  yLabel?: string;
}) {
  const X0 = 50;
  const X1 = 466;
  const Y0 = 34;
  const Y1 = 190;
  const MAX = 0.2;
  const slot = (X1 - X0) / REF.length;
  const bw = slot * 0.4;
  const y = (v: number) => Y1 - (v / MAX) * (Y1 - Y0);
  return (
    <svg viewBox="0 0 480 240" role="img" aria-label={`${refLabel}, ${curLabel}`} className="h-auto w-full">
      <line x1={X0} y1={Y1} x2={X1} y2={Y1} className="stroke-ink-300" />
      <line x1={X0} y1={Y0} x2={X0} y2={Y1} className="stroke-ink-300" />
      {[0, 0.1, 0.2].map((t) => (
        <g key={t}>
          <line x1={X0 - 3} y1={y(t)} x2={X0} y2={y(t)} className="stroke-ink-300" />
          <text x={X0 - 6} y={y(t) + 3} textAnchor="end" className="fill-ink-500 text-[9px]">
            {Math.round(t * 100)}%
          </text>
        </g>
      ))}
      {REF.map((r, i) => {
        const cx = X0 + slot * i + slot / 2;
        return (
          <g key={i}>
            <rect x={cx - bw - 1} y={y(r)} width={bw} height={Y1 - y(r)} className="fill-ink-300" />
            <rect x={cx + 1} y={y(CUR[i])} width={bw} height={Y1 - y(CUR[i])} className="fill-accent-500" />
            <text x={cx} y={Y1 + 12} textAnchor="middle" className="fill-ink-500 text-[9px]">
              {i + 1}
            </text>
          </g>
        );
      })}
      <rect x={X0 + 8} y={10} width={10} height={10} className="fill-ink-300" />
      <text x={X0 + 22} y={19} className="fill-ink-600 text-[10px]">
        {refLabel}
      </text>
      <rect x={X0 + 100} y={10} width={10} height={10} className="fill-accent-500" />
      <text x={X0 + 114} y={19} className="fill-ink-600 text-[10px]">
        {curLabel}
      </text>
      <text x={(X0 + X1) / 2} y={226} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {xLabel}
      </text>
      <text x={12} y={(Y0 + Y1) / 2} textAnchor="middle" transform={`rotate(-90 12 ${(Y0 + Y1) / 2})`} className="fill-ink-500 text-[10px]">
        {yLabel}
      </text>
    </svg>
  );
}
