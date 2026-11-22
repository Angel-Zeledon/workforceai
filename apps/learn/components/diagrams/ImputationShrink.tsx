/**
 * Five observed values (2, 4, 6, 8, 10; mean 6, variance 8) and the same
 * column after five missing rows are filled with the mean (variance 4).
 * Imputed dots stack on the mean and pull the spread in.
 */
const W = 480;
const H = 150;
const X0 = 30;
const X1 = 450;
const MAX = 12;

const px = (v: number) => X0 + (v / MAX) * (X1 - X0);

const OBSERVED = [2, 4, 6, 8, 10];

function Strip({ y, label, imputed }: { y: number; label: string; imputed: number }) {
  return (
    <g>
      <text x={X0} y={y - 40} className="fill-ink-700 text-[11px] font-medium">
        {label}
      </text>
      <line x1={X0} y1={y} x2={X1} y2={y} className="stroke-ink-300" />
      {[0, 2, 4, 6, 8, 10, 12].map((t) => (
        <text key={t} x={px(t)} y={y + 14} textAnchor="middle" className="fill-ink-500 text-[9px]">
          {t}
        </text>
      ))}
      {OBSERVED.map((v) => (
        <circle key={v} cx={px(v)} cy={y - 8} r={4.5} className="fill-ink-900" />
      ))}
      {Array.from({ length: imputed }, (_, i) => (
        <circle key={i} cx={px(6)} cy={y - 8 - (i + 1) * 9} r={4.5} className="fill-accent-500" />
      ))}
    </g>
  );
}

export default function ImputationShrink({
  beforeLabel = 'Observed values: variance 8',
  afterLabel = 'After filling 5 missing rows with the mean: variance 4',
}: {
  beforeLabel?: string;
  afterLabel?: string;
}) {
  return (
    <svg viewBox={`0 0 ${W} ${H + 40}`} role="img" aria-label={`${beforeLabel}; ${afterLabel}`} className="h-auto w-full">
      <Strip y={52} label={beforeLabel} imputed={0} />
      <Strip y={168} label={afterLabel} imputed={5} />
    </svg>
  );
}
