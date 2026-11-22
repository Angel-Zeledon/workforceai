/**
 * Isolation: random cuts separate an unusual point in very few steps, while a
 * point inside a dense group needs many. Used by "Anomaly detection".
 */
const DENSE: Array<[number, number]> = [
  [150, 110], [160, 118], [168, 104], [176, 124], [184, 112], [192, 120], [156, 130],
  [172, 96], [188, 134], [164, 140], [200, 104], [180, 150], [146, 98],
];

export default function IsolationPath({
  outlierLabel = 'Unusual row: isolated after 2 cuts',
  normalLabel = 'Typical row: needs many cuts',
  cutLabel = 'Random cut',
}: {
  outlierLabel?: string;
  normalLabel?: string;
  cutLabel?: string;
}) {
  return (
    <svg viewBox="0 0 480 220" role="img" aria-label={`${outlierLabel}. ${normalLabel}`} className="h-auto w-full">
      <rect x={10} y={10} width={460} height={170} rx={4} className="fill-white stroke-ink-200" />
      <line x1={320} y1={10} x2={320} y2={180} strokeWidth={1.5} strokeDasharray="5 3" className="stroke-ink-500" />
      <text x={326} y={26} className="fill-ink-500 text-[10px]">{`1`}</text>
      <line x1={320} y1={70} x2={470} y2={70} strokeWidth={1.5} strokeDasharray="5 3" className="stroke-ink-500" />
      <text x={326} y={84} className="fill-ink-500 text-[10px]">{`2`}</text>
      {DENSE.map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r={4} className="fill-accent-500" />
      ))}
      <circle cx={402} cy={36} r={6} strokeWidth={2} className="fill-amber-500 stroke-ink-900" />
      <rect x={168} y={110} width={40} height={30} rx={2} fill="none" strokeWidth={1} strokeDasharray="2 2" className="stroke-ink-400" />
      <line x1={16} y1={200} x2={40} y2={200} strokeWidth={1.5} strokeDasharray="5 3" className="stroke-ink-500" />
      <text x={46} y={204} className="fill-ink-500 text-[10px]">{cutLabel}</text>
      <circle cx={170} cy={200} r={5} strokeWidth={2} className="fill-amber-500 stroke-ink-900" />
      <text x={180} y={204} className="fill-ink-500 text-[10px]">{outlierLabel}</text>
      <circle cx={400} cy={200} r={4} className="fill-accent-500" />
      <text x={408} y={204} textAnchor="start" className="fill-ink-500 text-[10px]">{normalLabel.split(':')[0]}</text>
    </svg>
  );
}
