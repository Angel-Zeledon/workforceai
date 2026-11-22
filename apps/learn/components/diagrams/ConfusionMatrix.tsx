/**
 * A confusion matrix: rows are the true class, columns the predicted class.
 * Defaults to a two-class spam example; pass `matrix` and `labels` for more
 * classes. `highlightRow` outlines one row (recall reads along a row),
 * `highlightCol` one column (precision reads down a column).
 *
 *   <ConfusionMatrix highlightRow={0} />
 *   <ConfusionMatrix matrix={[[42,6,2],[5,22,3],[1,2,17]]} labels={['Cat','Dog','Bird']} highlightCol={1} />
 */
export default function ConfusionMatrix({
  matrix = [
    [30, 10],
    [5, 155],
  ],
  labels = ['Spam', 'Not spam'],
  trueLabel = 'True class',
  predictedLabel = 'Predicted class',
  highlightRow,
  highlightCol,
}: {
  matrix?: number[][];
  labels?: string[];
  trueLabel?: string;
  predictedLabel?: string;
  highlightRow?: number;
  highlightCol?: number;
}) {
  const n = matrix.length;
  const CELL = n <= 2 ? 84 : 64;
  const LEFT = 120;
  const TOP = 52;
  const W = LEFT + n * CELL + 16;
  const H = TOP + n * CELL + 12;
  const max = Math.max(...matrix.flat());
  const tags = n === 2 ? [['TP', 'FN'], ['FP', 'TN']] : null;
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${trueLabel} / ${predictedLabel}: ${labels.join(', ')}`}
      className="h-auto w-full max-w-md"
    >
      <text x={LEFT + (n * CELL) / 2} y={14} textAnchor="middle" className="fill-ink-500 text-[11px]">
        {predictedLabel}
      </text>
      <text x={12} y={TOP + (n * CELL) / 2} textAnchor="middle" transform={`rotate(-90 12 ${TOP + (n * CELL) / 2})`} className="fill-ink-500 text-[11px]">
        {trueLabel}
      </text>
      {labels.map((l, i) => (
        <g key={l}>
          <text x={LEFT + i * CELL + CELL / 2} y={TOP - 8} textAnchor="middle" className="fill-ink-700 text-[11px]">
            {l}
          </text>
          <text x={LEFT - 8} y={TOP + i * CELL + CELL / 2 + 4} textAnchor="end" className="fill-ink-700 text-[11px]">
            {l}
          </text>
        </g>
      ))}
      {matrix.map((row, r) =>
        row.map((v, c) => {
          const diag = r === c;
          return (
            <g key={`${r}-${c}`}>
              <rect
                x={LEFT + c * CELL}
                y={TOP + r * CELL}
                width={CELL}
                height={CELL}
                strokeWidth={1}
                className={`${diag ? 'fill-accent-500' : 'fill-ink-300'} stroke-surface`}
                fillOpacity={0.12 + 0.78 * (v / max)}
              />
              <text
                x={LEFT + c * CELL + CELL / 2}
                y={TOP + r * CELL + CELL / 2 + (tags ? 2 : 5)}
                textAnchor="middle"
                className="fill-ink-900 text-[14px] font-medium"
              >
                {v}
              </text>
              {tags ? (
                <text x={LEFT + c * CELL + CELL / 2} y={TOP + r * CELL + CELL / 2 + 18} textAnchor="middle" className="fill-ink-600 text-[10px]">
                  {tags[r][c]}
                </text>
              ) : null}
            </g>
          );
        }),
      )}
      {highlightRow !== undefined ? (
        <rect x={LEFT} y={TOP + highlightRow * CELL} width={n * CELL} height={CELL} fill="none" strokeWidth={2.5} className="stroke-accent-700" />
      ) : null}
      {highlightCol !== undefined ? (
        <rect x={LEFT + highlightCol * CELL} y={TOP} width={CELL} height={n * CELL} fill="none" strokeWidth={2.5} strokeDasharray="6 3" className="stroke-amber-600" />
      ) : null}
    </svg>
  );
}
