/**
 * A tilted cloud of points with its two principal axes. The long axis is the
 * first component (direction of maximum variance); the short one is
 * perpendicular. One point is projected onto the first axis.
 */
const ANGLE = (38 * Math.PI) / 180;
// Fixed (u, v) coordinates along and across the long axis, so the picture never changes.
const UV: [number, number][] = [
  [-92, 6],
  [-80, -9],
  [-70, 12],
  [-58, -4],
  [-50, 14],
  [-41, -11],
  [-33, 3],
  [-24, 12],
  [-17, -8],
  [-8, 2],
  [0, -13],
  [6, 9],
  [14, -3],
  [22, 14],
  [30, -9],
  [38, 4],
  [47, -12],
  [55, 10],
  [64, -2],
  [72, 12],
  [84, -7],
  [93, 3],
];
const HOT = 19;

export default function PcaAxes({
  firstLabel = 'PC1: most variance',
  secondLabel = 'PC2',
  projectionLabel = 'projection on PC1',
  xLabel = 'feature 1',
  yLabel = 'feature 2',
  title = 'A cloud of points and its principal axes',
}: {
  firstLabel?: string;
  secondLabel?: string;
  projectionLabel?: string;
  xLabel?: string;
  yLabel?: string;
  title?: string;
}) {
  const cx = 200;
  const cy = 125;
  const toXY = (u: number, v: number) => ({
    x: cx + u * Math.cos(ANGLE) - v * Math.sin(ANGLE),
    y: cy - (u * Math.sin(ANGLE) + v * Math.cos(ANGLE)),
  });
  const a1 = toXY(115, 0);
  const a1n = toXY(-115, 0);
  const a2 = toXY(0, 50);
  const a2n = toXY(0, -50);
  const hp = toXY(UV[HOT][0], UV[HOT][1]);
  const hproj = toXY(UV[HOT][0], 0);
  return (
    <svg viewBox="0 0 480 240" role="img" aria-label={title} className="h-auto w-full">
      <rect x={0.5} y={0.5} width={479} height={239} rx={10} className="fill-surface stroke-ink-200" />
      <line x1={20} y1={220} x2={340} y2={220} className="stroke-ink-300" />
      <line x1={20} y1={220} x2={20} y2={20} className="stroke-ink-300" />
      <line x1={a1n.x} y1={a1n.y} x2={a1.x} y2={a1.y} className="stroke-accent-600" strokeWidth={2.2} />
      <line x1={a2n.x} y1={a2n.y} x2={a2.x} y2={a2.y} className="stroke-ink-500" strokeWidth={1.6} strokeDasharray="5 3" />
      {UV.map(([u, v], i) => {
        const p = toXY(u, v);
        return <circle key={i} cx={p.x} cy={p.y} r={3} className={i === HOT ? 'fill-accent-600' : 'fill-ink-700'} />;
      })}
      <line x1={hp.x} y1={hp.y} x2={hproj.x} y2={hproj.y} className="stroke-accent-600" strokeDasharray="2 2" />
      <circle cx={hproj.x} cy={hproj.y} r={3} className="fill-accent-200 stroke-accent-600" />
      <text x={a1.x + 8} y={a1.y + 3} className="fill-accent-700 text-[11px] font-medium">
        {firstLabel}
      </text>
      <text x={a2.x + 8} y={a2.y + 3} className="fill-ink-600 text-[11px]">
        {secondLabel}
      </text>
      <text x={hproj.x + 10} y={hproj.y + 14} className="fill-ink-500 text-[10px]">
        {projectionLabel}
      </text>
      <text x={340} y={214} textAnchor="end" className="fill-ink-500 text-[10px]">
        {xLabel}
      </text>
      <text x={26} y={30} className="fill-ink-500 text-[10px]">
        {yLabel}
      </text>
    </svg>
  );
}
