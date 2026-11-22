/**
 * Everything that must be versioned to reproduce a result, and how the
 * pieces link: data version, recipe version, settings (seed), run, model
 * version, deployment. Labels are props for translations.
 */
export default function VersionChain({
  items = [
    { title: 'Dataset', note: 'version' },
    { title: 'Recipe', note: 'pipeline version' },
    { title: 'Settings', note: 'seed, folds' },
    { title: 'Run', note: 'scores, logs' },
    { title: 'Model', note: 'version + hash' },
    { title: 'Endpoint', note: 'serves one version' },
  ],
  lineageLabel = 'Lineage: each arrow is a recorded link you can follow backwards',
}: {
  items?: { title: string; note: string }[];
  lineageLabel?: string;
}) {
  const n = items.length;
  const w = 66;
  const gap = (460 - n * w) / (n - 1);
  return (
    <svg viewBox="0 0 480 140" role="img" aria-label={items.map((i) => i.title).join(' to ')} className="h-auto w-full">
      <defs>
        <marker id="vc-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-500" />
        </marker>
      </defs>
      {items.map((it, i) => {
        const x = 10 + i * (w + gap);
        const last = i === n - 1;
        return (
          <g key={it.title}>
            <rect x={x} y={34} width={w} height={56} rx={8} className={last ? 'fill-accent-50 stroke-accent-600' : 'fill-ink-100 stroke-ink-300'} />
            <text x={x + w / 2} y={58} textAnchor="middle" className="fill-ink-800 text-[11px] font-medium">
              {it.title}
            </text>
            <text x={x + w / 2} y={76} textAnchor="middle" className="fill-ink-500 text-[8.5px]">
              {it.note}
            </text>
            {i < n - 1 && <line x1={x + w + 2} y1={62} x2={x + w + gap - 2} y2={62} strokeWidth={1.5} markerEnd="url(#vc-arrow)" className="stroke-ink-500" />}
          </g>
        );
      })}
      <text x={240} y={118} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {lineageLabel}
      </text>
    </svg>
  );
}
