/**
 * Naive Bayes as a product: prior times the likelihood of each clue, one bar
 * per class. Numbers match the worked example (spam 0.15 vs not spam 0.0333,
 * which normalise to 0.82 and 0.18).
 */
const W = 480;
const H = 220;
const MAX = 0.15;
const BAR = 280;

const ROWS = [
  { name: 'Spam', parts: ['prior 0.40', 'P(free) 0.75', 'P(invoice) 0.50'], value: 0.15, post: '0.82' },
  { name: 'Not spam', parts: ['prior 0.60', 'P(free) 0.17', 'P(invoice) 0.33'], value: 0.0333, post: '0.18' },
];

export default function BayesBars({
  labels = { spam: 'Spam', ham: 'Not spam', product: 'prior x likelihoods', posterior: 'after normalising' },
}: {
  labels?: { spam: string; ham: string; product: string; posterior: string };
}) {
  const names = [labels.spam, labels.ham];
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Two bars: the spam score 0.15 is about four and a half times the not-spam score 0.033"
      className="h-auto w-full"
    >
      <text x={20} y={22} className="fill-ink-500 text-[11px]">
        {labels.product}
      </text>
      {ROWS.map((r, i) => {
        const y = 40 + i * 84;
        return (
          <g key={r.name}>
            <text x={20} y={y + 12} className="fill-ink-800 text-[11px] font-medium">
              {names[i]}
            </text>
            <rect x={20} y={y + 20} width={(r.value / MAX) * BAR} height={26} rx={4} className={i === 0 ? 'fill-accent-500' : 'fill-ink-300'} />
            <text x={26 + (r.value / MAX) * BAR} y={y + 38} className="fill-ink-700 text-[11px] font-medium">
              {r.value === 0.15 ? '0.15' : '0.033'}
            </text>
            <text x={20} y={y + 62} className="fill-ink-500 text-[10px]">
              {r.parts.join('  x  ')}
            </text>
            <text x={W - 20} y={y + 38} textAnchor="end" className={`text-[12px] font-medium ${i === 0 ? 'fill-accent-700' : 'fill-ink-600'}`}>
              {r.post}
            </text>
          </g>
        );
      })}
      <text x={W - 20} y={22} textAnchor="end" className="fill-ink-500 text-[11px]">
        {labels.posterior}
      </text>
    </svg>
  );
}
