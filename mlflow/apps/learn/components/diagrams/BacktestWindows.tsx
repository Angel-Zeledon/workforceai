/**
 * Expanding and sliding backtests of the same series. Each row is one fold:
 * grey = training window, blue = the horizon that is scored, dashed = data
 * not used in that fold. Matches how mymlflow builds its time-series folds:
 * the step between folds equals the horizon and the last fold ends at the
 * end of the training series.
 */
const W = 480;
const ROW = 22;
const LEFT = 62;
const RIGHT = 470;
const FOLDS = 3;
const CELLS = 24;
const H_CELLS = 4;
const WINDOW = 12;

type Strategy = 'expanding' | 'sliding';

function span(strategy: Strategy, k: number) {
  const trainEnd = CELLS - H_CELLS * (FOLDS - k);
  const trainStart = strategy === 'expanding' ? 0 : trainEnd - WINDOW;
  return { trainStart, trainEnd, validEnd: trainEnd + H_CELLS };
}

export default function BacktestWindows({
  foldLabel = 'Fold',
  trainLabel = 'Train',
  validLabel = 'Score',
  unusedLabel = 'Not used',
  expandingLabel = 'Expanding window',
  slidingLabel = 'Sliding window',
  timeLabel = 'Time',
}: {
  foldLabel?: string;
  trainLabel?: string;
  validLabel?: string;
  unusedLabel?: string;
  expandingLabel?: string;
  slidingLabel?: string;
  timeLabel?: string;
}) {
  const cw = (RIGHT - LEFT) / CELLS;
  const blockH = 14;
  const groupH = 22 + FOLDS * ROW;
  const H = groupH * 2 + 30;
  const groups: { s: Strategy; label: string }[] = [
    { s: 'expanding', label: expandingLabel },
    { s: 'sliding', label: slidingLabel },
  ];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${expandingLabel}; ${slidingLabel}`} className="h-auto w-full">
      {groups.map((g, gi) => {
        const gy = gi * groupH;
        return (
          <g key={g.s}>
            <text x={LEFT} y={gy + 12} className="fill-ink-700 text-[11px] font-medium">
              {g.label}
            </text>
            {Array.from({ length: FOLDS }, (_, k) => {
              const { trainStart, trainEnd, validEnd } = span(g.s, k + 1);
              const y = gy + 20 + k * ROW;
              return (
                <g key={k}>
                  <text x={LEFT - 8} y={y + 11} textAnchor="end" className="fill-ink-500 text-[10px]">
                    {foldLabel} {k + 1}
                  </text>
                  {trainStart > 0 && (
                    <rect
                      x={LEFT + 1}
                      y={y}
                      width={trainStart * cw - 2}
                      height={blockH}
                      rx={3}
                      strokeDasharray="3 3"
                      className="fill-surface stroke-ink-300"
                    />
                  )}
                  <rect
                    x={LEFT + trainStart * cw + 1}
                    y={y}
                    width={(trainEnd - trainStart) * cw - 2}
                    height={blockH}
                    rx={3}
                    className="fill-ink-200"
                  />
                  <rect
                    x={LEFT + trainEnd * cw + 1}
                    y={y}
                    width={(validEnd - trainEnd) * cw - 2}
                    height={blockH}
                    rx={3}
                    className="fill-accent-500"
                  />
                  {validEnd < CELLS && (
                    <rect
                      x={LEFT + validEnd * cw + 1}
                      y={y}
                      width={(CELLS - validEnd) * cw - 2}
                      height={blockH}
                      rx={3}
                      strokeDasharray="3 3"
                      className="fill-surface stroke-ink-300"
                    />
                  )}
                </g>
              );
            })}
          </g>
        );
      })}
      <g transform={`translate(${LEFT},${H - 14})`} className="text-[10px]">
        <rect width={12} height={10} rx={2} className="fill-ink-200" />
        <text x={17} y={9} className="fill-ink-600">
          {trainLabel}
        </text>
        <rect x={70} width={12} height={10} rx={2} className="fill-accent-500" />
        <text x={87} y={9} className="fill-ink-600">
          {validLabel}
        </text>
        <rect x={140} width={12} height={10} rx={2} strokeDasharray="3 3" className="fill-surface stroke-ink-300" />
        <text x={157} y={9} className="fill-ink-600">
          {unusedLabel}
        </text>
        <text x={RIGHT - LEFT} y={9} textAnchor="end" className="fill-ink-500">
          {timeLabel} &#8594;
        </text>
      </g>
    </svg>
  );
}
