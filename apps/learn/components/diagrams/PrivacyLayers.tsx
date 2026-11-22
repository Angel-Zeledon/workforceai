/**
 * Four habits that protect personal data across a model's life: collect
 * less, limit who can see it, keep a record of who did what, protect
 * secrets. Labels are props for translations.
 */
export default function PrivacyLayers({
  steps = [
    { title: 'Collect less', note: 'Only columns the model needs' },
    { title: 'Reduce detail', note: 'Bands instead of exact values' },
    { title: 'Limit access', note: 'Roles and private projects' },
    { title: 'Keep a record', note: 'Audit log of changes' },
  ],
}: {
  steps?: { title: string; note: string }[];
}) {
  const w = 104;
  const gap = (460 - steps.length * w) / (steps.length - 1);
  return (
    <svg viewBox="0 0 480 130" role="img" aria-label={steps.map((s) => s.title).join(', ')} className="h-auto w-full">
      <defs>
        <marker id="pl-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-500" />
        </marker>
      </defs>
      {steps.map((s, i) => {
        const x = 10 + i * (w + gap);
        return (
          <g key={s.title}>
            <rect x={x} y={20} width={w} height={84} rx={8} className={i === 0 ? 'fill-accent-50 stroke-accent-600' : 'fill-ink-100 stroke-ink-300'} />
            <text x={x + w / 2} y={44} textAnchor="middle" className="fill-ink-500 text-[10px]">
              {i + 1}
            </text>
            <text x={x + w / 2} y={64} textAnchor="middle" className="fill-ink-800 text-[12px] font-medium">
              {s.title}
            </text>
            <text x={x + w / 2} y={84} textAnchor="middle" className="fill-ink-600 text-[8.5px]">
              {s.note}
            </text>
            {i < steps.length - 1 && <line x1={x + w + 2} y1={62} x2={x + w + gap - 2} y2={62} strokeWidth={1.5} markerEnd="url(#pl-arrow)" className="stroke-ink-500" />}
          </g>
        );
      })}
    </svg>
  );
}
