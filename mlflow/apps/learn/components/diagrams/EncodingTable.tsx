/**
 * Three categories of a City column (Lima 3 rows, Madrid 6, Quito 1 out of
 * 10) under three encodings. Ordinal codes follow alphabetical order of the
 * categories; frequency is the share of training rows.
 */
const W = 480;
const ROW = 30;

const CITIES = ['Lima', 'Madrid', 'Quito'];
const ONE_HOT = [
  [1, 0, 0],
  [0, 1, 0],
  [0, 0, 1],
];
const ORDINAL = [0, 1, 2];
const FREQ = ['0.3', '0.6', '0.1'];

export default function EncodingTable({
  categoryLabel = 'City',
  oneHotLabel = 'One-hot (3 columns)',
  ordinalLabel = 'Ordinal',
  frequencyLabel = 'Frequency',
}: {
  categoryLabel?: string;
  oneHotLabel?: string;
  ordinalLabel?: string;
  frequencyLabel?: string;
}) {
  const H = 40 + CITIES.length * ROW;
  const colCat = 12;
  const colOne = 120;
  const colOrd = 296;
  const colFreq = 392;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${categoryLabel}: ${oneHotLabel}, ${ordinalLabel}, ${frequencyLabel}`} className="h-auto w-full">
      <rect x={4} y={4} width={W - 8} height={26} rx={4} className="fill-ink-100" />
      <text x={colCat} y={21} className="fill-ink-700 text-[11px] font-medium">
        {categoryLabel}
      </text>
      <text x={colOne} y={21} className="fill-ink-700 text-[11px] font-medium">
        {oneHotLabel}
      </text>
      <text x={colOrd} y={21} className="fill-ink-700 text-[11px] font-medium">
        {ordinalLabel}
      </text>
      <text x={colFreq} y={21} className="fill-ink-700 text-[11px] font-medium">
        {frequencyLabel}
      </text>
      {CITIES.map((c, i) => {
        const y = 40 + i * ROW;
        return (
          <g key={c}>
            <line x1={4} y1={y - 4} x2={W - 4} y2={y - 4} className="stroke-ink-200" />
            <text x={colCat} y={y + 14} className="fill-ink-800 text-[11px]">
              {c}
            </text>
            {ONE_HOT[i].map((v, k) => (
              <g key={k}>
                <rect x={colOne + k * 40} y={y + 1} width={32} height={18} rx={3} className={v ? 'fill-accent-500' : 'fill-ink-100'} />
                <text x={colOne + k * 40 + 16} y={y + 14} textAnchor="middle" className={`${v ? 'fill-surface' : 'fill-ink-500'} text-[10px]`}>
                  {v}
                </text>
              </g>
            ))}
            <text x={colOrd} y={y + 14} className="fill-ink-800 text-[11px]">
              {ORDINAL[i]}
            </text>
            <text x={colFreq} y={y + 14} className="fill-ink-800 text-[11px]">
              {FREQ[i]}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
