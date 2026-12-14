/** Choropleth: regions are bundled SVG paths (`GET /dashboard-maps/{region}`, cached), tinted by value. */
import { useQuery } from '@tanstack/react-query';
import { dashboardsDepthApi } from '@/api/dashboardsDepth';
import type { PanelResult } from '@/api/dashboardTypes';
import { heatFill, matrixRange } from '@/components/dashboards/depth.helpers';
import { activateKey, type ChartCtx } from '@/components/dashboards/charts/ctx';

/** The label of the data row a region stands for (what a click selects): the row whose label names the region. */
// eslint-disable-next-line react-refresh/only-export-components
export function regionLabel(p: Pick<PanelResult, 'rows'>, region: { id: string; name: string }, a3?: string): string {
  const want = new Set([region.id, region.name, a3 ?? ''].filter(Boolean).map((s) => s.toLowerCase()));
  for (const r of p.rows ?? []) {
    const l = String(r[0] ?? '');
    if (want.has(l.toLowerCase())) return l;
  }
  return region.name;
}

export function MapChart({ p, ctx, words }: { p: PanelResult; ctx: ChartCtx; words: { unmatched: string; low: string; high: string; loading: string; failed: string } }) {
  const region = p.map_region ?? 'world';
  const geo = useQuery({ queryKey: ['dashboard-map', region], queryFn: () => dashboardsDepthApi.map(region), staleTime: Infinity, gcTime: Infinity });
  const regs = p.regions ?? [];
  if (geo.isLoading) return <p className="text-sm text-ink-500">{words.loading}</p>;
  if (!regs.length && !geo.data) return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  if (geo.isError || !geo.data) return <p className="text-sm text-ink-500">{words.failed}</p>;
  const byId = new Map(regs.map((r) => [r.id, r]));
  const range = matrixRange([regs.map((r) => r.value)]);
  const base = ctx.colors[0] as string;
  const [x0, y0, w, h] = geo.data.viewBox;
  const summary = `${p.title}: ${regs
    .slice()
    .sort((a, b) => b.value - a.value)
    .slice(0, 8)
    .map((r) => `${r.name} ${ctx.fmt(r.value)}`)
    .join(', ')}`;
  return (
    <figure className="m-0">
      <svg viewBox={`${x0} ${y0} ${w} ${h}`} className="h-auto w-full" role={ctx.onMark ? 'group' : 'img'} aria-label={summary}>
        {geo.data.features.map((f) => {
          const r = byId.get(f.id) ?? byId.get(f.a3);
          const fill = r ? heatFill(r.value, range, base) : null;
          const label = r ? regionLabel(p, r, f.a3) : f.name;
          const title = r ? `${f.name}: ${ctx.fmt(r.value)}` : f.name;
          const act = () => ctx.onMark?.({ label, value: r?.value ?? null, index: 0 });
          const clickable = !!ctx.onMark && !!r;
          return (
            <path
              key={f.id}
              d={f.d}
              fill={fill ?? 'currentColor'}
              fillOpacity={fill ? 1 : 0.07}
              stroke="currentColor"
              strokeOpacity={r && ctx.picked(label) ? 0.9 : 0.25}
              strokeWidth={r && ctx.picked(label) ? 1.5 : 0.4}
              vectorEffect="non-scaling-stroke"
              {...(clickable
                ? { role: 'button', tabIndex: 0, 'aria-label': title, 'aria-pressed': ctx.picked(label), className: 'cursor-pointer', onClick: act, onKeyDown: (e: React.KeyboardEvent) => activateKey(e, act) }
                : {})}
            >
              <title>{title}</title>
            </path>
          );
        })}
      </svg>
      {range ? (
        <figcaption className="mt-1 flex items-center gap-2 text-xs text-ink-500">
          <span>{`${words.low} ${ctx.fmt(range.lo)}`}</span>
          <span className="h-2 w-24 rounded" style={{ background: `linear-gradient(to right, ${heatFill(range.lo, range, base)}, ${heatFill(range.hi, range, base)})` }} aria-hidden="true" />
          <span>{`${words.high} ${ctx.fmt(range.hi)}`}</span>
        </figcaption>
      ) : null}
      {p.unmatched ? <p className="text-xs text-ink-400">{words.unmatched}</p> : null}
    </figure>
  );
}
