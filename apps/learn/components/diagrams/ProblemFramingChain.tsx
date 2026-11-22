/**
 * From a business question to a success criterion: the five things to write
 * down before any model is trained.
 */
type Step = { title: string; example: string };

const DEFAULTS: Step[] = [
  { title: 'Decision', example: 'Who gets a retention offer?' },
  { title: 'Unit', example: 'One customer per quarter' },
  { title: 'Target', example: 'Leaves within 90 days: yes or no' },
  { title: 'Task', example: 'Classification' },
  { title: 'Success', example: 'Net value above doing nothing' },
];

function wrap(text: string, max = 19): string[] {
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

export default function ProblemFramingChain({ steps = DEFAULTS }: { steps?: Step[] }) {
  const w = 118;
  const gap = 14;
  const total = steps.length * w + (steps.length - 1) * gap;
  return (
    <svg
      viewBox={`0 0 ${total} 112`}
      role="img"
      aria-label={steps.map((s) => `${s.title}: ${s.example}`).join('. ')}
      className="h-auto w-full"
    >
      <defs>
        <marker id="pfc-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-400" />
        </marker>
      </defs>
      {steps.map((s, i) => {
        const x = i * (w + gap);
        const last = i === steps.length - 1;
        return (
          <g key={s.title}>
            <rect
              x={x + 0.5}
              y={8.5}
              width={w - 1}
              height={94}
              rx={10}
              className={last ? 'fill-accent-50 stroke-accent-500' : 'fill-surface stroke-ink-300'}
              strokeWidth={1.2}
            />
            <text x={x + w / 2} y={34} textAnchor="middle" className="fill-ink-500 text-[9px] font-semibold uppercase">
              {i + 1}
            </text>
            <text x={x + w / 2} y={54} textAnchor="middle" className="fill-ink-900 text-[12px] font-semibold">
              {s.title}
            </text>
            {wrap(s.example).map((line, j) => (
              <text key={j} x={x + w / 2} y={72 + j * 12} textAnchor="middle" className="fill-ink-600 text-[10px]">
                {line}
              </text>
            ))}
            {!last && (
              <line x1={x + w + 1} y1={55} x2={x + w + gap - 2} y2={55} className="stroke-ink-400" strokeWidth={1.5} markerEnd="url(#pfc-arrow)" />
            )}
          </g>
        );
      })}
    </svg>
  );
}
