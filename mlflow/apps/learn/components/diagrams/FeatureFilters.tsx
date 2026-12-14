/**
 * Eight columns pass through three filters in order: low variance, high
 * correlation, low importance. Dashed boxes mark where a column is dropped.
 */
const COLS: { name: string; dropAt: 0 | 1 | 2 | 3 }[] = [
  { name: 'country', dropAt: 1 },
  { name: 'age', dropAt: 0 },
  { name: 'income', dropAt: 0 },
  { name: 'income_k', dropAt: 2 },
  { name: 'visits', dropAt: 0 },
  { name: 'flag', dropAt: 1 },
  { name: 'tenure', dropAt: 0 },
  { name: 'row_noise', dropAt: 3 },
];

export default function FeatureFilters({
  stages = ['1. Low variance', '2. High correlation', '3. Low importance'],
  inputLabel = 'All columns',
  keptLabel = 'Kept',
  title = 'Eight columns pass through three filters',
}: {
  stages?: string[];
  inputLabel?: string;
  keptLabel?: string;
  title?: string;
}) {
  const colW = 50;
  const gap = 6;
  const left = 8;
  const rowY = [28, 80, 132, 184];
  const labels = [inputLabel, ...stages];
  return (
    <svg viewBox="0 0 480 236" role="img" aria-label={title} className="h-auto w-full">
      {rowY.map((y, r) => (
        <text key={r} x={left} y={y - 6} className="fill-ink-500 text-[10px]">
          {labels[r]}
        </text>
      ))}
      <text x={472} y={rowY[3] - 6} textAnchor="end" className="fill-accent-700 text-[10px] font-medium">
        {keptLabel}
      </text>
      {COLS.map((c, i) => {
        const x = left + i * (colW + gap);
        // A column is drawn in row 0 and in each later row up to the one where it is dropped.
        return [0, 1, 2, 3].map((r) => {
          const dropRow = c.dropAt === 0 ? 4 : c.dropAt;
          if (r > dropRow) return null;
          const dropped = r === dropRow;
          const kept = r === 3 && !dropped;
          return (
            <g key={`${c.name}-${r}`}>
              <rect
                x={x}
                y={rowY[r]}
                width={colW}
                height={24}
                rx={5}
                strokeDasharray={dropped ? '3 3' : undefined}
                className={dropped ? 'fill-surface stroke-ink-300' : kept ? 'fill-accent-100 stroke-accent-500' : 'fill-ink-100 stroke-ink-300'}
              />
              <text x={x + colW / 2} y={rowY[r] + 15} textAnchor="middle" className={`text-[8px] ${dropped ? 'fill-ink-400' : 'fill-ink-700'}`}>
                {c.name}
              </text>
            </g>
          );
        });
      })}
    </svg>
  );
}
