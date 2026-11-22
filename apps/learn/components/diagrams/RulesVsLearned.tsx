/**
 * Rules versus learned models: in classic programming a person writes the
 * rules; in machine learning the rules are found from examples.
 */
type Labels = {
  rulesTitle: string;
  learnedTitle: string;
  data: string;
  rules: string;
  answers: string;
  examples: string;
  model: string;
  newData: string;
  predictions: string;
};

const DEFAULTS: Labels = {
  rulesTitle: 'Rules written by a person',
  learnedTitle: 'Rules learned from examples',
  data: 'Data',
  rules: 'Rules',
  answers: 'Answers',
  examples: 'Past answers',
  model: 'Model',
  newData: 'New data',
  predictions: 'Predictions',
};

function Box({ x, y, w = 92, label, accent = false }: { x: number; y: number; w?: number; label: string; accent?: boolean }) {
  return (
    <g>
      <rect
        x={x}
        y={y}
        width={w}
        height={34}
        rx={8}
        className={accent ? 'fill-accent-50 stroke-accent-500' : 'fill-surface stroke-ink-300'}
        strokeWidth={1.2}
      />
      <text x={x + w / 2} y={y + 21} textAnchor="middle" className="fill-ink-800 text-[11px] font-medium">
        {label}
      </text>
    </g>
  );
}

function Arrow({ x1, y1, x2, y2 }: { x1: number; y1: number; x2: number; y2: number }) {
  return <line x1={x1} y1={y1} x2={x2} y2={y2} className="stroke-ink-400" strokeWidth={1.5} markerEnd="url(#rvl-arrow)" />;
}

export default function RulesVsLearned({ labels = {} }: { labels?: Partial<Labels> }) {
  const l = { ...DEFAULTS, ...labels };
  return (
    <svg
      viewBox="0 0 640 250"
      role="img"
      aria-label={`${l.rulesTitle}: ${l.data} and ${l.rules} give ${l.answers}. ${l.learnedTitle}: ${l.data} and ${l.examples} give a ${l.model}; the ${l.model} turns ${l.newData} into ${l.predictions}.`}
      className="h-auto w-full"
    >
      <defs>
        <marker id="rvl-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-400" />
        </marker>
      </defs>

      <rect x={0.5} y={0.5} width={319} height={249} rx={10} className="fill-surface stroke-ink-200" />
      <text x={160} y={26} textAnchor="middle" className="fill-ink-600 text-[12px] font-semibold">
        {l.rulesTitle}
      </text>
      <Box x={24} y={64} label={l.data} />
      <Box x={24} y={124} label={l.rules} accent />
      <Arrow x1={116} y1={81} x2={196} y2={116} />
      <Arrow x1={116} y1={141} x2={196} y2={130} />
      <Box x={200} y={100} label={l.answers} w={96} />
      <text x={160} y={218} textAnchor="middle" className="fill-ink-500 text-[10px]">
        if amount &gt; 1000 then review
      </text>

      <rect x={320.5} y={0.5} width={319} height={249} rx={10} className="fill-surface stroke-ink-200" />
      <text x={480} y={26} textAnchor="middle" className="fill-accent-700 text-[12px] font-semibold">
        {l.learnedTitle}
      </text>
      <Box x={344} y={50} label={l.data} />
      <Box x={344} y={94} label={l.examples} />
      <Arrow x1={436} y1={67} x2={500} y2={92} />
      <Arrow x1={436} y1={111} x2={500} y2={102} />
      <Box x={504} y={80} label={l.model} w={96} accent />
      <Box x={344} y={160} label={l.newData} />
      <Arrow x1={436} y1={177} x2={500} y2={150} />
      <Arrow x1={552} y1={116} x2={552} y2={150} />
      <Box x={504} y={154} label={l.predictions} w={96} />
      <text x={480} y={218} textAnchor="middle" className="fill-ink-500 text-[10px]">
        the rule comes out of the data
      </text>
    </svg>
  );
}
