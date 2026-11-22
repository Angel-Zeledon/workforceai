/**
 * A model card as a one-page sheet with its usual sections. Labels are
 * props for translations.
 */
export default function ModelCardSheet({
  title = 'Model card: churn-classifier v3',
  sections = [
    'Intended use and users',
    'Out of scope',
    'Training data',
    'Metrics, overall and by group',
    'Limitations and known risks',
    'Version, owner, date',
  ],
}: {
  title?: string;
  sections?: string[];
}) {
  return (
    <svg viewBox="0 0 480 250" role="img" aria-label={`${title}: ${sections.join(', ')}`} className="h-auto w-full">
      <rect x={110} y={8} width={260} height={234} rx={8} className="fill-surface stroke-ink-300" />
      <rect x={110} y={8} width={260} height={32} rx={8} className="fill-accent-50 stroke-accent-600" />
      <text x={240} y={29} textAnchor="middle" className="fill-accent-700 text-[11.5px] font-medium">
        {title}
      </text>
      {sections.map((s, i) => {
        const y = 62 + i * 29;
        return (
          <g key={s}>
            <rect x={126} y={y - 9} width={12} height={12} rx={2} className="fill-ink-200" />
            <text x={146} y={y + 1} className="fill-ink-800 text-[11px]">
              {s}
            </text>
            <line x1={146} y1={y + 8} x2={340} y2={y + 8} strokeDasharray="2 3" className="stroke-ink-200" />
          </g>
        );
      })}
    </svg>
  );
}
