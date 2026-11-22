/**
 * Silhouette of one point: a is the mean distance to its own cluster, b the
 * mean distance to the nearest other cluster. Used by "Evaluating clusters".
 */
const A_PTS: Array<[number, number]> = [
  [60, 90], [80, 72], [74, 112], [96, 98], [58, 64],
];
const B_PTS: Array<[number, number]> = [
  [250, 70], [272, 96], [236, 104], [262, 126], [284, 72],
];

export default function SilhouetteIllustration({
  aLabel = 'a: mean distance to own cluster',
  bLabel = 'b: mean distance to nearest other cluster',
  formulaLabel = 's = (b - a) / max(a, b)',
  ownLabel = 'Own cluster',
  otherLabel = 'Nearest other cluster',
}: {
  aLabel?: string;
  bLabel?: string;
  formulaLabel?: string;
  ownLabel?: string;
  otherLabel?: string;
}) {
  const me: [number, number] = [90, 84];
  return (
    <svg viewBox="0 0 480 230" role="img" aria-label={`${aLabel}; ${bLabel}; ${formulaLabel}`} className="h-auto w-full">
      <ellipse cx={76} cy={88} rx={52} ry={50} className="fill-accent-50 stroke-accent-500" />
      <ellipse cx={262} cy={98} rx={50} ry={46} className="fill-ink-100 stroke-ink-300" />
      <text x={76} y={24} textAnchor="middle" className="fill-ink-500 text-[10px]">{ownLabel}</text>
      <text x={262} y={36} textAnchor="middle" className="fill-ink-500 text-[10px]">{otherLabel}</text>
      {A_PTS.map(([x, y], i) => (
        <line key={`a${i}`} x1={me[0]} y1={me[1]} x2={x} y2={y} strokeWidth={1.2} className="stroke-accent-500" />
      ))}
      {B_PTS.map(([x, y], i) => (
        <line key={`b${i}`} x1={me[0]} y1={me[1]} x2={x} y2={y} strokeWidth={1} strokeDasharray="4 3" className="stroke-ink-400" />
      ))}
      {A_PTS.map(([x, y], i) => (
        <circle key={`pa${i}`} cx={x} cy={y} r={4} className="fill-accent-500" />
      ))}
      {B_PTS.map(([x, y], i) => (
        <circle key={`pb${i}`} cx={x} cy={y} r={4} className="fill-ink-400" />
      ))}
      <circle cx={me[0]} cy={me[1]} r={6} strokeWidth={2} className="fill-white stroke-ink-900" />
      <line x1={16} y1={176} x2={44} y2={176} strokeWidth={1.5} className="stroke-accent-500" />
      <text x={50} y={180} className="fill-ink-500 text-[10px]">{aLabel}</text>
      <line x1={16} y1={194} x2={44} y2={194} strokeWidth={1} strokeDasharray="4 3" className="stroke-ink-400" />
      <text x={50} y={198} className="fill-ink-500 text-[10px]">{bLabel}</text>
      <text x={16} y={220} className="fill-ink-800 text-[12px] font-medium">{formulaLabel}</text>
    </svg>
  );
}
