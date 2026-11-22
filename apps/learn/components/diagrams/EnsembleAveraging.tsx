/**
 * Several noisy fits of the same curve and their average. The individual
 * models scatter around the truth; the average scatters less. Used by
 * "Why ensembles work". Labels are props for translations.
 */
const W = 480;
const H = 260;
const X0 = 30;
const X1 = 460;
const YM = 130;
const AMP = 70;

const truth = (t: number) => Math.sin(t * Math.PI * 2);
const WOBBLES: Array<[number, number, number]> = [
  [0.45, 5, 0.3],
  [0.4, 7, 1.9],
  [0.5, 4, 3.4],
  [0.35, 9, 5.0],
  [0.45, 6, 2.6],
];
const model = (i: number) => (t: number) => truth(t) + WOBBLES[i][0] * Math.sin(WOBBLES[i][1] * t * Math.PI + WOBBLES[i][2]);
const average = (t: number) => WOBBLES.reduce((s, _, i) => s + model(i)(t), 0) / WOBBLES.length;

const px = (t: number) => X0 + t * (X1 - X0);
const py = (v: number) => YM - v * AMP;
function path(f: (t: number) => number): string {
  const out: string[] = [];
  for (let i = 0; i <= 80; i++) {
    const t = i / 80;
    out.push(`${i ? 'L' : 'M'}${px(t).toFixed(1)},${py(f(t)).toFixed(1)}`);
  }
  return out.join(' ');
}

export default function EnsembleAveraging({
  modelsLabel = 'Individual models',
  averageLabel = 'Average of the models',
  truthLabel = 'True pattern',
}: {
  modelsLabel?: string;
  averageLabel?: string;
  truthLabel?: string;
}) {
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${modelsLabel}, ${averageLabel}, ${truthLabel}`} className="h-auto w-full">
      <line x1={X0} y1={YM} x2={X1} y2={YM} className="stroke-ink-200" />
      {WOBBLES.map((_, i) => (
        <path key={i} d={path(model(i))} fill="none" strokeWidth={1.2} className="stroke-ink-300" />
      ))}
      <path d={path(truth)} fill="none" strokeWidth={2} strokeDasharray="5 3" className="stroke-ink-600" />
      <path d={path(average)} fill="none" strokeWidth={3} className="stroke-accent-600" />
      <g className="text-[11px]">
        <line x1={30} y1={236} x2={52} y2={236} strokeWidth={1.5} className="stroke-ink-300" />
        <text x={58} y={240} className="fill-ink-500">{modelsLabel}</text>
        <line x1={170} y1={236} x2={192} y2={236} strokeWidth={2} strokeDasharray="5 3" className="stroke-ink-600" />
        <text x={198} y={240} className="fill-ink-500">{truthLabel}</text>
        <line x1={290} y1={236} x2={312} y2={236} strokeWidth={3} className="stroke-accent-600" />
        <text x={318} y={240} className="fill-accent-700">{averageLabel}</text>
      </g>
    </svg>
  );
}
