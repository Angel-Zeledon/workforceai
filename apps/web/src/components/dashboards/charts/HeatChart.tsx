/** Heat map and retention matrix: an accessible table whose cells are tinted by value (the number is always written in the cell). */
import type { PanelResult } from '@/api/dashboardTypes';
import { heatFill, heatLabel, heatTextOn, matrixRange } from '@/components/dashboards/depth.helpers';
import { activateKey, type ChartCtx } from '@/components/dashboards/charts/ctx';

export function HeatChart({ p, ctx, truncatedNote }: { p: PanelResult; ctx: ChartCtx; truncatedNote: string }) {
  const h = p.heat;
  if (!h || !h.ys.length || !h.xs.length) return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  const range = matrixRange(h.values);
  const base = ctx.colors[0] as string;
  return (
    <div>
      <div className="max-h-72 overflow-auto" tabIndex={0} role="region" aria-label={`${p.title}: ${h.value_label}`}>
        <table className="w-full border-separate border-spacing-0.5 text-xs">
          <caption className="sr-only">{`${h.y_label} / ${h.x_label}: ${h.value_label}`}</caption>
          <thead>
            <tr>
              <th scope="col" className="px-1 py-0.5 text-left font-medium text-ink-500">
                {h.y_label}
              </th>
              {h.xs.map((x) => (
                <th key={x} scope="col" className="px-1 py-0.5 text-center font-medium text-ink-500">
                  {x}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {h.ys.map((y, yi) => (
              <tr key={`${y}-${yi}`}>
                <th scope="row" className="whitespace-nowrap px-1 py-0.5 text-left font-medium text-ink-600 dark:text-ink-300">
                  {ctx.onMark ? (
                    <button type="button" aria-pressed={ctx.picked(y)} className="text-left underline-offset-2 hover:underline" onClick={() => ctx.onMark?.({ label: y, value: null, index: yi })}>
                      {y}
                    </button>
                  ) : (
                    y
                  )}
                </th>
                {h.xs.map((x, xi) => {
                  const v = h.values[yi]?.[xi] ?? null;
                  const fill = heatFill(v, range, base);
                  const act = () => ctx.onMark?.({ label: y, value: v, index: yi });
                  return (
                    <td
                      key={`${x}-${xi}`}
                      title={`${y} / ${x}: ${v === null ? '-' : heatLabel(v, h.percent, ctx.locale)}`}
                      className={`rounded px-1.5 py-1 text-center tabular-nums ${ctx.onMark ? 'cursor-pointer' : ''}`}
                      style={{ background: fill ?? undefined, color: v !== null && range ? heatTextOn(v, range) : undefined }}
                      {...(ctx.onMark ? { onClick: act, onKeyDown: (e: React.KeyboardEvent) => activateKey(e, act), tabIndex: 0 } : {})}
                    >
                      {v === null ? <span aria-label="-">·</span> : heatLabel(v, h.percent, ctx.locale)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {h.truncated ? <p className="mt-1 text-xs text-ink-400">{truncatedNote}</p> : null}
    </div>
  );
}
