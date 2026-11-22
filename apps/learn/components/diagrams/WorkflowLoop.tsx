/**
 * The six-step machine learning loop: data, pipeline, train, compare, deploy,
 * monitor, and back to data. Matches the project Overview stepper.
 */
const DEFAULTS = ['Data', 'Pipeline', 'Train', 'Compare', 'Deploy', 'Monitor'];

export default function WorkflowLoop({
  steps = DEFAULTS,
  feedback = 'New data and drift send you back',
}: {
  steps?: string[];
  feedback?: string;
}) {
  const w = 86;
  const gap = 18;
  const total = steps.length * w + (steps.length - 1) * gap;
  const y = 34;
  const first = w / 2;
  const last = total - w / 2;
  return (
    <svg
      viewBox={`0 0 ${total} 130`}
      role="img"
      aria-label={`${steps.join(' then ')}, then back to ${steps[0]}: ${feedback}`}
      className="h-auto w-full"
    >
      <defs>
        <marker id="wfl-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-400" />
        </marker>
      </defs>
      {steps.map((s, i) => {
        const x = i * (w + gap);
        const hot = i === steps.length - 1;
        return (
          <g key={s}>
            <rect
              x={x + 0.5}
              y={y - 20}
              width={w - 1}
              height={40}
              rx={10}
              className={hot ? 'fill-accent-50 stroke-accent-500' : 'fill-surface stroke-ink-300'}
              strokeWidth={1.2}
            />
            <text x={x + w / 2} y={y - 2} textAnchor="middle" className="fill-ink-400 text-[9px] font-semibold">
              {i + 1}
            </text>
            <text x={x + w / 2} y={y + 12} textAnchor="middle" className="fill-ink-900 text-[12px] font-semibold">
              {s}
            </text>
            {i < steps.length - 1 && (
              <line x1={x + w + 1} y1={y} x2={x + w + gap - 2} y2={y} className="stroke-ink-400" strokeWidth={1.5} markerEnd="url(#wfl-arrow)" />
            )}
          </g>
        );
      })}
      <path
        d={`M${last},${y + 21} C${last},${y + 76} ${first},${y + 76} ${first},${y + 22}`}
        fill="none"
        strokeWidth={1.5}
        strokeDasharray="5 4"
        className="stroke-accent-600"
        markerEnd="url(#wfl-arrow)"
      />
      <text x={total / 2} y={y + 72} textAnchor="middle" className="fill-accent-700 text-[11px] font-medium">
        {feedback}
      </text>
    </svg>
  );
}
