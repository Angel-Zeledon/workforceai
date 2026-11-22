/**
 * Three ways values go missing, drawn as small tables. Each cell is a value;
 * a hollow cell is missing. Column "Age" is always filled, column "Income" has
 * the gaps.
 */
type Labels = { mcar: string; mar: string; mnar: string; mcarNote: string; marNote: string; mnarNote: string; age: string; income: string };

const DEFAULTS: Labels = {
  mcar: 'MCAR',
  mar: 'MAR',
  mnar: 'MNAR',
  mcarNote: 'Gaps are random',
  marNote: 'Gaps depend on Age (seen)',
  mnarNote: 'Gaps depend on the Income itself',
  age: 'Age',
  income: 'Income',
};

// Ten rows, sorted by age for MAR and by income for MNAR so the pattern is visible.
const ROWS = 10;
const MISSING: Record<'mcar' | 'mar' | 'mnar', number[]> = {
  mcar: [1, 4, 8],
  mar: [7, 8, 9], // oldest rows
  mnar: [7, 8, 9], // highest incomes
};

export default function MissingnessPatterns({ labels = {} }: { labels?: Partial<Labels> }) {
  const l = { ...DEFAULTS, ...labels };
  const kinds: ('mcar' | 'mar' | 'mnar')[] = ['mcar', 'mar', 'mnar'];
  const pw = 190;
  const gap = 12;
  const cell = 16;
  return (
    <svg
      viewBox={`0 0 ${pw * 3 + gap * 2} 250`}
      role="img"
      aria-label={`${l.mcar}: ${l.mcarNote}. ${l.mar}: ${l.marNote}. ${l.mnar}: ${l.mnarNote}.`}
      className="h-auto w-full"
    >
      {kinds.map((k, i) => {
        const x0 = i * (pw + gap);
        const miss = MISSING[k];
        return (
          <g key={k} transform={`translate(${x0},0)`}>
            <rect x={0.5} y={0.5} width={pw - 1} height={249} rx={10} className="fill-surface stroke-ink-200" />
            <text x={pw / 2} y={24} textAnchor="middle" className={`text-[13px] font-semibold ${k === 'mnar' ? 'fill-accent-700' : 'fill-ink-800'}`}>
              {l[k]}
            </text>
            <text x={pw / 2 - 30} y={48} textAnchor="middle" className="fill-ink-500 text-[10px]">
              {l.age}
            </text>
            <text x={pw / 2 + 30} y={48} textAnchor="middle" className="fill-ink-500 text-[10px]">
              {l.income}
            </text>
            {Array.from({ length: ROWS }).map((_, r) => {
              const y = 54 + r * (cell + 2);
              const isMissing = miss.includes(r);
              return (
                <g key={r}>
                  <rect x={pw / 2 - 30 - cell * 1.6} y={y} width={cell * 3.2} height={cell} rx={3} className="fill-ink-200" />
                  <rect
                    x={pw / 2 + 30 - cell * 1.6}
                    y={y}
                    width={cell * 3.2}
                    height={cell}
                    rx={3}
                    className={isMissing ? 'fill-surface stroke-accent-600' : 'fill-ink-200'}
                    strokeDasharray={isMissing ? '3 2' : undefined}
                    strokeWidth={isMissing ? 1.4 : 0}
                  />
                </g>
              );
            })}
            <text x={pw / 2} y={242} textAnchor="middle" className="fill-ink-600 text-[10px]">
              {l[`${k}Note` as 'mcarNote']}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
