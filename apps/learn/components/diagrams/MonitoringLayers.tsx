/**
 * Three layers of production monitoring, from the fastest signal to the
 * slowest. Labels are props so a translation can pass its own words.
 */
export default function MonitoringLayers({
  rows = [
    { title: 'Service health', what: 'Requests, errors, p50 and p95 latency', when: 'Seconds' },
    { title: 'Data health', what: 'Are the inputs still like the training data? (drift)', when: 'Hours to days' },
    { title: 'Model health', what: 'Are the predictions still right? Needs true labels', when: 'Days to months' },
  ],
  whenHeader = 'Signal arrives in',
}: {
  rows?: { title: string; what: string; when: string }[];
  whenHeader?: string;
}) {
  const fills = ['fill-accent-50', 'fill-ink-100', 'fill-ink-50'];
  return (
    <svg viewBox="0 0 480 220" role="img" aria-label={rows.map((r) => r.title).join(', ')} className="h-auto w-full">
      <text x={470} y={16} textAnchor="end" className="fill-ink-500 text-[10px]">
        {whenHeader}
      </text>
      {rows.map((r, i) => {
        const y = 26 + i * 62;
        return (
          <g key={r.title}>
            <rect x={10} y={y} width={460} height={54} rx={8} className={`${fills[i % fills.length]} stroke-ink-300`} />
            <text x={24} y={y + 22} className="fill-ink-800 text-[13px] font-medium">
              {r.title}
            </text>
            <text x={24} y={y + 41} className="fill-ink-600 text-[10.5px]">
              {r.what}
            </text>
            <text x={456} y={y + 31} textAnchor="end" className="fill-accent-700 text-[11px] font-medium">
              {r.when}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
