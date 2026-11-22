/**
 * A leaderboard drawn as bars with the baseline as a dashed reference line.
 * A model only earns its place by clearing the line by a margin that matters.
 */
type Item = { name: string; value: number };

const DEFAULT_ITEMS: Item[] = [
  { name: 'Model A', value: 0.31 },
  { name: 'Model B', value: 0.4 },
  { name: 'Model C', value: 0.52 },
];

export default function BaselineBars({
  items = DEFAULT_ITEMS,
  baseline = 0.3,
  baselineLabel = 'Baseline',
  metricLabel = 'Score (higher is better)',
  max = 0.6,
}: {
  items?: Item[];
  baseline?: number;
  baselineLabel?: string;
  metricLabel?: string;
  max?: number;
}) {
  const W = 560;
  const rowH = 38;
  const left = 96;
  const right = 40;
  const top = 30;
  const plotW = W - left - right;
  const H = top + items.length * rowH + 30;
  const sx = (v: number) => left + (v / max) * plotW;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${metricLabel}. ${baselineLabel} ${baseline}. ${items.map((i) => `${i.name} ${i.value}`).join(', ')}`}
      className="h-auto w-full"
    >
      <text x={left} y={16} className="fill-ink-500 text-[10px]">
        {metricLabel}
      </text>
      <line x1={left} y1={top - 4} x2={left} y2={H - 26} className="stroke-ink-300" />
      {items.map((it, i) => {
        const y = top + i * rowH;
        const beats = it.value > baseline;
        return (
          <g key={it.name}>
            <text x={left - 8} y={y + 19} textAnchor="end" className="fill-ink-700 text-[11px]">
              {it.name}
            </text>
            <rect
              x={left}
              y={y + 5}
              width={sx(it.value) - left}
              height={22}
              rx={4}
              className={beats ? 'fill-accent-500' : 'fill-ink-300'}
            />
            <text x={sx(it.value) + 6} y={y + 21} className="fill-ink-700 text-[11px] font-medium">
              {it.value.toFixed(2)}
            </text>
          </g>
        );
      })}
      <line
        x1={sx(baseline)}
        y1={top - 8}
        x2={sx(baseline)}
        y2={H - 26}
        strokeWidth={1.8}
        strokeDasharray="6 4"
        className="stroke-ink-800"
      />
      <text x={sx(baseline)} y={H - 10} textAnchor="middle" className="fill-ink-800 text-[11px] font-semibold">
        {baselineLabel} {baseline.toFixed(2)}
      </text>
    </svg>
  );
}
