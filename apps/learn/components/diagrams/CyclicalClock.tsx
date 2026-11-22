/**
 * Hours of the day on a circle. Hour 23 and hour 0 are one hour apart on the
 * clock, although the raw numbers differ by 23. The (sin, cos) pair is the
 * position of the point on this circle.
 */
export default function CyclicalClock({
  title = 'Hour of day as a point on a circle',
  rawLabel = 'Raw numbers: 23 and 0 are far apart',
  encodedLabel = 'As sin and cos: they are neighbours',
  rawDistance = 'distance 23',
  encodedDistance = 'distance 0.26',
}: {
  title?: string;
  rawLabel?: string;
  encodedLabel?: string;
  rawDistance?: string;
  encodedDistance?: string;
}) {
  const cx = 130;
  const cy = 120;
  const r = 82;
  const pos = (h: number, rad = r) => {
    const a = (2 * Math.PI * h) / 24;
    return { x: cx + rad * Math.sin(a), y: cy - rad * Math.cos(a) };
  };
  return (
    <svg viewBox="0 0 480 240" role="img" aria-label={title} className="h-auto w-full">
      <circle cx={cx} cy={cy} r={r} fill="none" className="stroke-ink-300" strokeWidth={1.5} />
      {Array.from({ length: 24 }, (_, h) => {
        const p = pos(h);
        const hot = h === 0 || h === 23;
        return <circle key={h} cx={p.x} cy={p.y} r={hot ? 4.5 : 2.5} className={hot ? 'fill-accent-600' : 'fill-ink-400'} />;
      })}
      {[0, 6, 12, 18].map((h) => {
        const p = pos(h, r + 16);
        return (
          <text key={h} x={p.x} y={p.y + 3} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {h}
          </text>
        );
      })}
      <text x={pos(23, r + 14).x - 4} y={pos(23, r + 14).y} textAnchor="end" className="fill-accent-700 text-[10px] font-medium">
        23
      </text>
      <g transform="translate(270,56)">
        <text className="fill-ink-600 text-[11px] font-medium">{rawLabel}</text>
        <line x1={0} y1={24} x2={190} y2={24} className="stroke-ink-300" />
        <circle cx={0} cy={24} r={4} className="fill-accent-600" />
        <circle cx={190} cy={24} r={4} className="fill-accent-600" />
        <text x={0} y={44} className="fill-ink-500 text-[10px]">
          0
        </text>
        <text x={190} y={44} textAnchor="end" className="fill-ink-500 text-[10px]">
          23
        </text>
        <text x={95} y={44} textAnchor="middle" className="fill-ink-500 text-[10px]">
          {rawDistance}
        </text>
      </g>
      <g transform="translate(270,140)">
        <text className="fill-ink-600 text-[11px] font-medium">{encodedLabel}</text>
        <circle cx={95} cy={30} r={4} className="fill-accent-600" />
        <circle cx={104} cy={28} r={4} className="fill-accent-600" fillOpacity={0.6} />
        <text x={95} y={52} textAnchor="middle" className="fill-ink-500 text-[10px]">
          {encodedDistance}
        </text>
      </g>
    </svg>
  );
}
