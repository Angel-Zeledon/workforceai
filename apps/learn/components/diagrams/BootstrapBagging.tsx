/**
 * Bagging: bootstrap samples drawn with replacement from one training set,
 * one model per sample, predictions averaged or voted. Used by "Bagging".
 */
const ROWS = [1, 2, 3, 4, 5, 6, 7, 8];
const SAMPLES = [
  [3, 1, 3, 7, 5, 8, 1, 2],
  [4, 4, 6, 2, 8, 5, 5, 1],
  [7, 2, 6, 6, 3, 1, 8, 4],
];
const W = 480;
const H = 270;
const CW = 26;

function Row({ ids, x, y, mark }: { ids: number[]; x: number; y: number; mark?: boolean }) {
  return (
    <g>
      {ids.map((id, i) => (
        <g key={i}>
          <rect x={x + i * (CW + 2)} y={y} width={CW} height={22} rx={3} className={mark ? 'fill-accent-50 stroke-accent-500' : 'fill-white stroke-ink-300'} />
          <text x={x + i * (CW + 2) + CW / 2} y={y + 15} textAnchor="middle" className="fill-ink-700 text-[11px]">{id}</text>
        </g>
      ))}
    </g>
  );
}

export default function BootstrapBagging({
  dataLabel = 'Training rows',
  sampleLabel = 'Bootstrap sample',
  modelLabel = 'Model',
  resultLabel = 'Average or vote',
}: {
  dataLabel?: string;
  sampleLabel?: string;
  modelLabel?: string;
  resultLabel?: string;
}) {
  const rowW = ROWS.length * (CW + 2);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${dataLabel}, ${sampleLabel}, ${modelLabel}, ${resultLabel}`} className="h-auto w-full">
      <text x={12} y={16} className="fill-ink-500 text-[11px]">{dataLabel}</text>
      <Row ids={ROWS} x={12} y={22} />
      {SAMPLES.map((s, k) => {
        const y = 80 + k * 56;
        return (
          <g key={k}>
            <path d={`M${12 + rowW / 2},46 L${12 + rowW / 2},${y - 6}`} fill="none" className="stroke-ink-300" />
            <text x={12} y={y - 8} className="fill-ink-500 text-[10px]">{`${sampleLabel} ${k + 1}`}</text>
            <Row ids={s} x={12} y={y} mark />
            <line x1={12 + rowW + 6} y1={y + 11} x2={282} y2={y + 11} className="stroke-ink-400" markerEnd="url(#bb-arrow)" />
            <rect x={286} y={y - 2} width={80} height={26} rx={5} className="fill-ink-100 stroke-ink-300" />
            <text x={326} y={y + 15} textAnchor="middle" className="fill-ink-700 text-[11px]">{`${modelLabel} ${k + 1}`}</text>
            <line x1={366} y1={y + 11} x2={398} y2={130} className="stroke-ink-400" />
          </g>
        );
      })}
      <rect x={398} y={114} width={74} height={34} rx={6} className="fill-accent-600" />
      <text x={435} y={128} textAnchor="middle" className="fill-white text-[10px] font-medium">{resultLabel.split(' ')[0]}</text>
      <text x={435} y={141} textAnchor="middle" className="fill-white text-[10px] font-medium">{resultLabel.split(' ').slice(1).join(' ')}</text>
      <defs>
        <marker id="bb-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0,0 L8,4 L0,8 z" className="fill-ink-400" />
        </marker>
      </defs>
    </svg>
  );
}
