/**
 * History followed by three simple forecasts over the same horizon:
 * naive (last value repeats), seasonal naive (last season repeats) and a
 * drift forecast (the average change continues). Deterministic synthetic
 * data (illustrative).
 */
const W = 480;
const H = 240;
const X0 = 40;
const X1 = 468;
const Y0 = 20;
const Y1 = 200;
const N_HIST = 36;
const SEASON = 12;
const HORIZON = 12;
const TOTAL = N_HIST + HORIZON;

const level = (t: number) => 100 + 0.8 * t;
const season = (t: number) => 14 * Math.sin((2 * Math.PI * t) / SEASON);
const y = (t: number) => level(t) + season(t) + 1.5 * Math.sin(t * 2.9);

const LO = 70;
const HI = 175;
const px = (t: number) => X0 + (t / (TOTAL - 1)) * (X1 - X0);
const py = (v: number) => Y1 - ((v - LO) / (HI - LO)) * (Y1 - Y0);

const naive = () => y(N_HIST - 1);
/** Repeat the value from the same position in the last full season. */
const snaive = (t: number) => y(t - SEASON * Math.ceil((t - N_HIST + 1) / SEASON));
const drift = (t: number) => y(N_HIST - 1) + ((y(N_HIST - 1) - y(0)) / (N_HIST - 1)) * (t - (N_HIST - 1));

function line(f: (t: number) => number, from: number, to: number): string {
  const pts: string[] = [];
  for (let t = from; t <= to; t++) pts.push(`${t === from ? 'M' : 'L'}${px(t).toFixed(1)},${py(f(t)).toFixed(1)}`);
  return pts.join(' ');
}

export default function ForecastBaselines({
  historyLabel = 'History',
  naiveLabel = 'Naive',
  seasonalLabel = 'Seasonal naive',
  driftLabel = 'Drift',
  horizonLabel = 'Forecast horizon',
  timeLabel = 'Time',
}: {
  historyLabel?: string;
  naiveLabel?: string;
  seasonalLabel?: string;
  driftLabel?: string;
  horizonLabel?: string;
  timeLabel?: string;
}) {
  const cut = px(N_HIST - 1);
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${historyLabel}, ${naiveLabel}, ${seasonalLabel}, ${driftLabel}`}
      className="h-auto w-full"
    >
      <rect x={cut} y={Y0} width={X1 - cut} height={Y1 - Y0} className="fill-accent-50" />
      <line x1={X0} y1={Y1} x2={X1} y2={Y1} className="stroke-ink-300" />
      <line x1={cut} y1={Y0} x2={cut} y2={Y1} strokeDasharray="4 4" className="stroke-ink-400" />
      <text x={(cut + X1) / 2} y={Y0 + 12} textAnchor="middle" className="fill-ink-500 text-[10px]">
        {horizonLabel}
      </text>
      <text x={X0 + 4} y={Y0 + 12} className="fill-ink-500 text-[10px]">
        {historyLabel}
      </text>
      <path d={line(y, 0, N_HIST - 1)} fill="none" strokeWidth={2} className="stroke-ink-900" />
      <path d={line(naive, N_HIST - 1, TOTAL - 1)} fill="none" strokeWidth={2} strokeDasharray="5 3" className="stroke-amber-500" />
      <path d={line(snaive, N_HIST - 1, TOTAL - 1)} fill="none" strokeWidth={2} strokeDasharray="5 3" className="stroke-emerald-600" />
      <path d={line(drift, N_HIST - 1, TOTAL - 1)} fill="none" strokeWidth={2} strokeDasharray="5 3" className="stroke-accent-600" />
      <g className="text-[10px]" transform={`translate(${X0},${H - 14})`}>
        <line x1={0} y1={-3} x2={16} y2={-3} strokeWidth={2} className="stroke-amber-500" />
        <text x={21} className="fill-ink-600">
          {naiveLabel}
        </text>
        <line x1={90} y1={-3} x2={106} y2={-3} strokeWidth={2} className="stroke-emerald-600" />
        <text x={111} className="fill-ink-600">
          {seasonalLabel}
        </text>
        <line x1={215} y1={-3} x2={231} y2={-3} strokeWidth={2} className="stroke-accent-600" />
        <text x={236} className="fill-ink-600">
          {driftLabel}
        </text>
        <text x={X1 - X0} textAnchor="end" className="fill-ink-500">
          {timeLabel} &#8594;
        </text>
      </g>
    </svg>
  );
}
