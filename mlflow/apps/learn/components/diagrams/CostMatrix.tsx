/**
 * A 2 x 2 table of what each kind of prediction outcome costs, with a worked
 * set of illustrative costs. Rows: what really happened. Columns: what the
 * model predicted.
 */
type Labels = {
  actual: string;
  predicted: string;
  yes: string;
  no: string;
  tp: string;
  fp: string;
  fn: string;
  tn: string;
};

const DEFAULTS: Labels = {
  actual: 'What really happened',
  predicted: 'What the model said',
  yes: 'Default',
  no: 'Repays',
  tp: 'Correct alarm: loan refused, loss avoided',
  fp: 'False alarm: good customer refused, margin lost',
  fn: 'Missed default: loan lost',
  tn: 'Correct: loan repaid',
};

function wrap(text: string, max: number): string[] {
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

export default function CostMatrix({
  labels = {},
  costs = { tp: '0', fp: '500', fn: '5,000', tn: '0' },
}: {
  labels?: Partial<Labels>;
  costs?: { tp: string; fp: string; fn: string; tn: string };
}) {
  const l = { ...DEFAULTS, ...labels };
  const cw = 190;
  const ch = 92;
  const ox = 110;
  const oy = 44;
  const cells = [
    { key: 'tp', col: 0, row: 0, text: l.tp, cost: costs.tp, bad: false },
    { key: 'fp', col: 1, row: 0, text: l.fp, cost: costs.fp, bad: true },
    { key: 'fn', col: 0, row: 1, text: l.fn, cost: costs.fn, bad: true },
    { key: 'tn', col: 1, row: 1, text: l.tn, cost: costs.tn, bad: false },
  ];
  return (
    <svg
      viewBox={`0 0 ${ox + cw * 2 + 4} ${oy + ch * 2 + 8}`}
      role="img"
      aria-label={`${l.predicted} by ${l.actual}: ${cells.map((c) => `${c.text} (${c.cost})`).join('; ')}`}
      className="h-auto w-full"
    >
      <text x={ox + cw} y={16} textAnchor="middle" className="fill-ink-600 text-[11px] font-semibold">
        {l.predicted}
      </text>
      <text x={ox + cw / 2} y={36} textAnchor="middle" className="fill-ink-800 text-[11px]">
        {l.yes}
      </text>
      <text x={ox + cw * 1.5} y={36} textAnchor="middle" className="fill-ink-800 text-[11px]">
        {l.no}
      </text>
      <text x={14} y={oy + ch} textAnchor="start" className="fill-ink-600 text-[11px] font-semibold">
        {wrap(l.actual, 14).map((line, i) => (
          <tspan key={i} x={14} dy={i === 0 ? -6 : 13}>
            {line}
          </tspan>
        ))}
      </text>
      <text x={ox - 8} y={oy + ch / 2 + 4} textAnchor="end" className="fill-ink-800 text-[11px]">
        {l.yes}
      </text>
      <text x={ox - 8} y={oy + ch * 1.5 + 4} textAnchor="end" className="fill-ink-800 text-[11px]">
        {l.no}
      </text>
      {cells.map((c) => {
        const x = ox + c.col * cw;
        const y = oy + c.row * ch;
        return (
          <g key={c.key}>
            <rect
              x={x + 2}
              y={y + 2}
              width={cw - 4}
              height={ch - 4}
              rx={8}
              className={c.bad ? 'fill-accent-50 stroke-accent-500' : 'fill-surface stroke-ink-300'}
              strokeWidth={1.2}
            />
            <text x={x + cw / 2} y={y + 30} textAnchor="middle" className="fill-ink-900 text-[16px] font-semibold">
              {c.cost}
            </text>
            {wrap(c.text, 30).map((line, i) => (
              <text key={i} x={x + cw / 2} y={y + 50 + i * 12} textAnchor="middle" className="fill-ink-600 text-[10px]">
                {line}
              </text>
            ))}
          </g>
        );
      })}
    </svg>
  );
}
