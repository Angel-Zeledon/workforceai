/**
 * Guarded retraining as a loop with a gate: retrain, compare, promote only
 * when the candidate beats the current model by the margin, and log every
 * outcome. Each label is a list of lines so translations control wrapping.
 */
export default function RetrainLoop({
  trigger = ['Schedule or', 'drift alert'],
  train = ['Retrain on the', 'latest data'],
  gate = ['Beats the current', 'model by the margin?'],
  yes = ['Promote a', 'new version'],
  no = ['Keep the', 'current model'],
  log = ['Write a decision log entry (always)'],
  yesLabel = 'yes',
  noLabel = 'no',
}: {
  trigger?: string[];
  train?: string[];
  gate?: string[];
  yes?: string[];
  no?: string[];
  log?: string[];
  yesLabel?: string;
  noLabel?: string;
}) {
  const lines = (cx: number, cy: number, text: string[], cls: string) =>
    text.map((t, i) => (
      <text key={i} x={cx} y={cy + (i - (text.length - 1) / 2) * 13 + 4} textAnchor="middle" className={cls}>
        {t}
      </text>
    ));
  const box = (x: number, y: number, w: number, text: string[], cls: string, textCls = 'fill-ink-800 text-[10.5px]') => (
    <g>
      <rect x={x} y={y} width={w} height={44} rx={8} className={cls} />
      {lines(x + w / 2, y + 22, text, textCls)}
    </g>
  );
  return (
    <svg viewBox="0 0 480 250" role="img" aria-label={[trigger, train, gate, yes, no, log].map((l) => l.join(' ')).join('; ')} className="h-auto w-full">
      <defs>
        <marker id="rl-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-500" />
        </marker>
      </defs>
      {box(8, 20, 110, trigger, 'fill-ink-100 stroke-ink-300')}
      {box(150, 20, 110, train, 'fill-ink-100 stroke-ink-300')}
      <path d="M375,10 L470,62 L375,114 L280,62 z" className="fill-accent-50 stroke-accent-600" />
      {lines(375, 62, gate, 'fill-ink-800 text-[10px]')}
      <line x1={118} y1={42} x2={148} y2={42} strokeWidth={1.5} markerEnd="url(#rl-arrow)" className="stroke-ink-500" />
      <line x1={260} y1={42} x2={296} y2={54} strokeWidth={1.5} markerEnd="url(#rl-arrow)" className="stroke-ink-500" />
      <line x1={330} y1={92} x2={250} y2={142} strokeWidth={1.5} markerEnd="url(#rl-arrow)" className="stroke-ink-500" />
      <line x1={420} y1={92} x2={420} y2={142} strokeWidth={1.5} markerEnd="url(#rl-arrow)" className="stroke-ink-500" />
      <text x={282} y={122} className="fill-ink-500 text-[10px]">
        {noLabel}
      </text>
      <text x={428} y={122} className="fill-ink-500 text-[10px]">
        {yesLabel}
      </text>
      {box(180, 144, 140, no, 'fill-surface stroke-ink-300')}
      {box(350, 144, 120, yes, 'fill-accent-500 stroke-accent-600', 'fill-white text-[10.5px]')}
      <path d="M250,188 L250,204 L410,204 L410,188" fill="none" strokeWidth={1.5} className="stroke-ink-500" />
      <line x1={330} y1={204} x2={330} y2={216} strokeWidth={1.5} markerEnd="url(#rl-arrow)" className="stroke-ink-500" />
      {box(210, 218, 240, log, 'fill-ink-100 stroke-ink-300')}
    </svg>
  );
}
