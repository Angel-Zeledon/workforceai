/**
 * Hyperparameters are chosen before training; parameters are learned by it.
 */
export default function ParametersVsHyperparameters({
  chosenTitle = 'You choose: hyperparameters',
  chosenItems = ['Tree depth', 'Number of neighbours', 'Regularisation strength'],
  dataLabel = 'Training data',
  trainLabel = 'Training',
  learnedTitle = 'Learned: parameters',
  learnedItems = ['Coefficients', 'Split thresholds', 'Leaf values'],
}: {
  chosenTitle?: string;
  chosenItems?: string[];
  dataLabel?: string;
  trainLabel?: string;
  learnedTitle?: string;
  learnedItems?: string[];
}) {
  return (
    <svg viewBox="0 0 480 240" role="img" aria-label={`${chosenTitle}; ${trainLabel}; ${learnedTitle}`} className="h-auto w-full">
      <defs>
        <marker id="pvh-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" className="fill-ink-500" />
        </marker>
      </defs>
      <rect x={110} y={12} width={260} height={78} rx={8} className="fill-amber-50 stroke-amber-500" />
      <text x={240} y={32} textAnchor="middle" className="fill-ink-900 text-[12px] font-medium">
        {chosenTitle}
      </text>
      {chosenItems.map((t, i) => (
        <text key={t} x={240} y={50 + i * 14} textAnchor="middle" className="fill-ink-600 text-[10px]">
          {t}
        </text>
      ))}
      <line x1={240} y1={90} x2={240} y2={126} className="stroke-ink-500" strokeWidth={1.5} markerEnd="url(#pvh-arrow)" />

      <rect x={8} y={130} width={120} height={64} rx={8} className="fill-ink-100 stroke-ink-300" />
      <text x={68} y={166} textAnchor="middle" className="fill-ink-700 text-[11px]">
        {dataLabel}
      </text>
      <line x1={128} y1={162} x2={176} y2={162} className="stroke-ink-500" strokeWidth={1.5} markerEnd="url(#pvh-arrow)" />

      <rect x={178} y={130} width={124} height={64} rx={8} className="fill-accent-50 stroke-accent-500" />
      <text x={240} y={166} textAnchor="middle" className="fill-accent-800 text-[12px] font-medium">
        {trainLabel}
      </text>
      <line x1={302} y1={162} x2={350} y2={162} className="stroke-ink-500" strokeWidth={1.5} markerEnd="url(#pvh-arrow)" />

      <rect x={352} y={116} width={122} height={92} rx={8} className="fill-emerald-50 stroke-emerald-600" />
      <text x={413} y={136} textAnchor="middle" className="fill-ink-900 text-[11px] font-medium">
        {learnedTitle}
      </text>
      {learnedItems.map((t, i) => (
        <text key={t} x={413} y={156 + i * 14} textAnchor="middle" className="fill-ink-600 text-[10px]">
          {t}
        </text>
      ))}
    </svg>
  );
}
