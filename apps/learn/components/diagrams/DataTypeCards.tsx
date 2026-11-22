/**
 * The five column types and the usual first step for each.
 */
type Card = { type: string; example: string; first: string };

const DEFAULTS: Card[] = [
  { type: 'Numeric', example: '34.5, 120, 0.02', first: 'Check range; scale if needed' },
  { type: 'Categorical', example: 'red, blue, green', first: 'One-hot encode' },
  { type: 'Ordinal', example: 'low < mid < high', first: 'Map to ranks 1, 2, 3' },
  { type: 'Text', example: 'free-form comments', first: 'Turn into counts or drop' },
  { type: 'Date', example: '2026-03-14', first: 'Extract parts: month, weekday' },
];

export default function DataTypeCards({ cards = DEFAULTS, firstStepLabel = 'First step' }: { cards?: Card[]; firstStepLabel?: string }) {
  const w = 120;
  const gap = 8;
  const total = cards.length * w + (cards.length - 1) * gap;
  return (
    <svg
      viewBox={`0 0 ${total} 130`}
      role="img"
      aria-label={cards.map((c) => `${c.type}, for example ${c.example}. ${firstStepLabel}: ${c.first}`).join('. ')}
      className="h-auto w-full"
    >
      {cards.map((c, i) => {
        const x = i * (w + gap);
        return (
          <g key={c.type}>
            <rect x={x + 0.5} y={0.5} width={w - 1} height={129} rx={10} className="fill-surface stroke-ink-300" />
            <rect x={x + 0.5} y={0.5} width={w - 1} height={30} rx={10} className="fill-accent-50" />
            <text x={x + w / 2} y={20} textAnchor="middle" className="fill-accent-700 text-[12px] font-semibold">
              {c.type}
            </text>
            <text x={x + w / 2} y={52} textAnchor="middle" className="fill-ink-700 text-[10px]">
              {c.example}
            </text>
            <line x1={x + 12} y1={70} x2={x + w - 12} y2={70} className="stroke-ink-200" />
            <text x={x + w / 2} y={86} textAnchor="middle" className="fill-ink-500 text-[9px] font-semibold uppercase">
              {firstStepLabel}
            </text>
            {wrapText(c.first, 17).map((line, j) => (
              <text key={j} x={x + w / 2} y={102 + j * 12} textAnchor="middle" className="fill-ink-800 text-[10px]">
                {line}
              </text>
            ))}
          </g>
        );
      })}
    </svg>
  );
}

function wrapText(text: string, max: number): string[] {
  const lines: string[] = [];
  let cur = '';
  for (const word of text.split(' ')) {
    if (cur && (cur + ' ' + word).length > max) {
      lines.push(cur);
      cur = word;
    } else {
      cur = cur ? cur + ' ' + word : word;
    }
  }
  if (cur) lines.push(cur);
  return lines;
}
