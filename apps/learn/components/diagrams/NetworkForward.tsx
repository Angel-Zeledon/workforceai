/**
 * A tiny neural network (2 inputs, 2 hidden ReLU units, 1 sigmoid output)
 * with the numbers of the worked example on the nodes: inputs 1 and 2,
 * hidden values 0.5 and 0, output score 0.7 and probability 0.668.
 */
const W = 480;
const H = 230;

const IN = [
  { y: 70, v: '1', n: 'x1' },
  { y: 160, v: '2', n: 'x2' },
];
const HID = [
  { y: 70, v: '0.5', n: 'h1' },
  { y: 160, v: '0', n: 'h2' },
];
const XS = [70, 230, 390];

export default function NetworkForward({
  labels = { input: 'Inputs', hidden: 'Hidden layer (ReLU)', output: 'Output (sigmoid)' },
}: {
  labels?: { input: string; hidden: string; output: string };
}) {
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="A network with two inputs, two hidden units and one output; every input connects to every hidden unit"
      className="h-auto w-full"
    >
      {IN.flatMap((a) =>
        HID.map((b) => (
          <line key={`${a.n}${b.n}`} x1={XS[0]} y1={a.y} x2={XS[1]} y2={b.y} className="stroke-ink-300" strokeWidth={1.5} />
        )),
      )}
      {HID.map((h) => (
        <line key={h.n} x1={XS[1]} y1={h.y} x2={XS[2]} y2={115} className="stroke-ink-300" strokeWidth={1.5} />
      ))}
      {IN.map((n) => (
        <g key={n.n}>
          <circle cx={XS[0]} cy={n.y} r={22} className="fill-surface stroke-ink-400" />
          <text x={XS[0]} y={n.y - 2} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {n.n}
          </text>
          <text x={XS[0]} y={n.y + 11} textAnchor="middle" className="fill-ink-800 text-[11px] font-medium">
            {n.v}
          </text>
        </g>
      ))}
      {HID.map((n) => (
        <g key={n.n}>
          <circle cx={XS[1]} cy={n.y} r={22} className="fill-accent-50 stroke-accent-500" />
          <text x={XS[1]} y={n.y - 2} textAnchor="middle" className="fill-ink-500 text-[10px]">
            {n.n}
          </text>
          <text x={XS[1]} y={n.y + 11} textAnchor="middle" className="fill-ink-800 text-[11px] font-medium">
            {n.v}
          </text>
        </g>
      ))}
      <circle cx={XS[2]} cy={115} r={26} className="fill-accent-100 stroke-accent-600" />
      <text x={XS[2]} y={112} textAnchor="middle" className="fill-ink-500 text-[10px]">
        p
      </text>
      <text x={XS[2]} y={126} textAnchor="middle" className="fill-ink-800 text-[11px] font-medium">
        0.668
      </text>
      {[labels.input, labels.hidden, labels.output].map((t, i) => (
        <text key={t} x={XS[i]} y={H - 12} textAnchor="middle" className="fill-ink-600 text-[10px]">
          {t}
        </text>
      ))}
    </svg>
  );
}
