/**
 * Blending versus stacking: the same base models either vote directly
 * (blend) or feed their out-of-fold predictions to a meta-learner (stack).
 */
function Box({
  x,
  y,
  w,
  h = 28,
  label,
  tone,
}: {
  x: number;
  y: number;
  w: number;
  h?: number;
  label: string;
  tone: 'base' | 'meta' | 'out';
}) {
  const cls =
    tone === 'base'
      ? 'fill-ink-100 stroke-ink-300'
      : tone === 'meta'
        ? 'fill-accent-50 stroke-accent-500'
        : 'fill-accent-600 stroke-accent-600';
  return (
    <g>
      <rect x={x} y={y} width={w} height={h} rx={5} className={cls} />
      <text
        x={x + w / 2}
        y={y + h / 2 + 4}
        textAnchor="middle"
        className={`${tone === 'out' ? 'fill-white' : 'fill-ink-800'} text-[11px]`}
      >
        {label}
      </text>
    </g>
  );
}

export default function StackingFlow({
  blendTitle = 'Blend',
  stackTitle = 'Stack',
  baseLabel = 'Model',
  voteLabel = 'Vote',
  oofLabel = 'Out-of-fold predictions',
  metaLabel = 'Meta-learner',
  outLabel = 'Prediction',
}: {
  blendTitle?: string;
  stackTitle?: string;
  baseLabel?: string;
  voteLabel?: string;
  oofLabel?: string;
  metaLabel?: string;
  outLabel?: string;
}) {
  const ys = [32, 72, 112];
  return (
    <svg
      viewBox="0 0 480 190"
      role="img"
      aria-label={`${blendTitle}: ${voteLabel}. ${stackTitle}: ${oofLabel}, ${metaLabel}`}
      className="h-auto w-full"
    >
      <text x={6} y={16} className="fill-ink-700 text-[12px] font-medium">
        {blendTitle}
      </text>
      <text x={252} y={16} className="fill-ink-700 text-[12px] font-medium">
        {stackTitle}
      </text>
      <line x1={238} y1={8} x2={238} y2={180} className="stroke-ink-200" />
      {ys.map((y, i) => (
        <g key={i}>
          <Box x={6} y={y} w={76} label={`${baseLabel} ${i + 1}`} tone="base" />
          <line x1={82} y1={y + 14} x2={110} y2={92} className="stroke-ink-400" />
          <Box x={252} y={y} w={76} label={`${baseLabel} ${i + 1}`} tone="base" />
          <line x1={328} y1={y + 14} x2={346} y2={92} className="stroke-ink-400" />
        </g>
      ))}
      <Box x={110} y={78} w={52} h={30} label={voteLabel} tone="meta" />
      <line x1={162} y1={93} x2={180} y2={93} className="stroke-ink-400" />
      <Box x={180} y={79} w={50} h={28} label="y" tone="out" />
      <rect x={346} y={64} width={64} height={58} rx={5} strokeDasharray="3 3" className="fill-white stroke-ink-300" />
      <text x={378} y={88} textAnchor="middle" className="fill-ink-500 text-[9px]">
        {oofLabel.split(' ')[0]}
      </text>
      <text x={378} y={100} textAnchor="middle" className="fill-ink-500 text-[9px]">
        {oofLabel.split(' ').slice(1).join(' ')}
      </text>
      <line x1={410} y1={93} x2={420} y2={93} className="stroke-ink-400" />
      <Box x={420} y={72} w={54} h={42} label="" tone="meta" />
      <text x={447} y={91} textAnchor="middle" className="fill-ink-800 text-[9px]">
        {metaLabel.split('-')[0]}
      </text>
      <text x={447} y={103} textAnchor="middle" className="fill-ink-800 text-[9px]">
        {metaLabel.split('-').slice(1).join('-')}
      </text>
      <text x={6} y={176} className="fill-ink-500 text-[10px]">
        {`${voteLabel} -> ${outLabel}`}
      </text>
      <text x={252} y={176} className="fill-ink-500 text-[10px]">
        {`${metaLabel} -> ${outLabel}`}
      </text>
    </svg>
  );
}
