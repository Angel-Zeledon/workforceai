/**
 * Schematic histograms of a right-skewed variable before and after a log
 * transform. The bar heights are illustrative, not measured data.
 */
const W = 480;
const H = 160;

const RAW = [14, 8, 4, 2, 1, 1];
const LOGGED = [1, 4, 9, 10, 5, 2];

function Hist({ x0, label, bars, axis }: { x0: number; label: string; bars: number[]; axis: string }) {
  const bw = 30;
  const max = 14;
  return (
    <g>
      <text x={x0} y={14} className="fill-ink-700 text-[11px] font-medium">
        {label}
      </text>
      {bars.map((b, i) => {
        const h = (b / max) * 90;
        return <rect key={i} x={x0 + i * (bw + 4)} y={116 - h} width={bw} height={h} rx={2} className="fill-accent-500" />;
      })}
      <line x1={x0 - 2} y1={116} x2={x0 + bars.length * (bw + 4)} y2={116} className="stroke-ink-300" />
      <text x={x0 + (bars.length * (bw + 4)) / 2} y={132} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {axis}
      </text>
    </g>
  );
}

export default function SkewTransform({
  beforeLabel = 'Skewed: a long right tail',
  afterLabel = 'After log: closer to symmetric',
  beforeAxis = 'Value',
  afterAxis = 'log(1 + value)',
  note = 'Schematic shapes',
}: {
  beforeLabel?: string;
  afterLabel?: string;
  beforeAxis?: string;
  afterAxis?: string;
  note?: string;
}) {
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${beforeLabel}; ${afterLabel}`} className="h-auto w-full">
      <Hist x0={12} label={beforeLabel} bars={RAW} axis={beforeAxis} />
      <Hist x0={258} label={afterLabel} bars={LOGGED} axis={afterAxis} />
      <text x={W - 8} y={H - 6} textAnchor="end" className="fill-ink-400 text-[9px]">
        {note}
      </text>
    </svg>
  );
}
