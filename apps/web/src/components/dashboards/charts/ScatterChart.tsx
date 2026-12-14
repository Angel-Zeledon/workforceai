/** Scatter plot: one dot per row, labelled when the data has a label column. */
import type { PanelResult } from '@/api/dashboardTypes';
import { H, PAD, W, scale, scatterBox, shortNumber } from '@/components/dashboards/charts/geometry';
import { activateKey, type ChartCtx } from '@/components/dashboards/charts/ctx';

export function ScatterChart({ p, ctx, truncatedNote }: { p: PanelResult; ctx: ChartCtx; truncatedNote: string }) {
  const pts = p.points ?? [];
  if (!pts.length) return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  const box = scatterBox(pts);
  const xName = p.x ?? '';
  const yName = p.series?.[0] ?? '';
  const px = (v: number) => scale(v, box.x, PAD.l, W - PAD.r);
  const py = (v: number) => scale(v, box.y, H - PAD.b, PAD.t);
  const summary = `${p.title}: ${yName} / ${xName}, ${pts.length}`;
  return (
    <figure className="m-0">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role={ctx.onMark ? 'group' : 'img'} aria-label={summary}>
        <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} stroke="currentColor" strokeOpacity="0.3" />
        <line x1={PAD.l} x2={PAD.l} y1={PAD.t} y2={H - PAD.b} stroke="currentColor" strokeOpacity="0.3" />
        {[box.x.lo, box.x.hi].map((v) => (
          <text key={`x${v}`} x={px(v)} y={H - 6} textAnchor="middle" fontSize="9" fill="currentColor" fillOpacity="0.6">
            {shortNumber(v, ctx.locale)}
          </text>
        ))}
        {[box.y.lo, box.y.hi].map((v) => (
          <text key={`y${v}`} x={PAD.l - 4} y={py(v) + 3} textAnchor="end" fontSize="9" fill="currentColor" fillOpacity="0.6">
            {shortNumber(v, ctx.locale)}
          </text>
        ))}
        {pts.map((q, i) => {
          const label = q.label ?? '';
          const title = `${label ? `${label}: ` : ''}${xName} ${ctx.fmt(q.x)}, ${yName} ${ctx.fmt(q.y)}`;
          const act = () => ctx.onMark?.({ label, value: q.y, index: i });
          const clickable = !!ctx.onMark && label !== '';
          return (
            <circle
              key={i}
              cx={px(q.x)}
              cy={py(q.y)}
              r={ctx.picked(label) && label ? 5 : 3.5}
              fill={ctx.colors[0]}
              fillOpacity="0.7"
              stroke={ctx.picked(label) && label ? 'currentColor' : 'none'}
              {...(clickable
                ? { role: 'button', tabIndex: 0, 'aria-label': title, 'aria-pressed': ctx.picked(label), className: 'cursor-pointer', onClick: act, onKeyDown: (e: React.KeyboardEvent) => activateKey(e, act) }
                : {})}
            >
              <title>{title}</title>
            </circle>
          );
        })}
      </svg>
      <figcaption className="mt-1 flex justify-between text-xs text-ink-500">
        <span>{xName}</span>
        <span>{yName}</span>
      </figcaption>
      {p.truncated_points ? <p className="text-xs text-ink-400">{truncatedNote}</p> : null}
    </figure>
  );
}
