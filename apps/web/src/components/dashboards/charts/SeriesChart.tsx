/** Category charts drawn as SVG: line, area, stacked bar, stacked area and combo (bars + lines). */
import type { PanelResult, Tone } from '@/api/dashboardTypes';
import {
  H,
  PAD,
  W,
  areaPath,
  bandCenter,
  domainOf,
  lineSegments,
  scale,
  seriesData,
  shortNumber,
  stackLayers,
  tickIndexes,
  type Domain,
} from '@/components/dashboards/charts/geometry';
import { activateKey, type ChartCtx } from '@/components/dashboards/charts/ctx';

type Kind = 'line' | 'area' | 'stacked_bar' | 'stacked_area' | 'combo';

export function SeriesChart({ p, kind, ctx }: { p: PanelResult; kind: Kind; ctx: ChartCtx }) {
  const data = seriesData(p);
  const n = data.labels.length;
  if (!n || !data.series.length) return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  const stacked = kind === 'stacked_bar' || kind === 'stacked_area';
  const lineNames = new Set(kind === 'combo' ? (p.line_series ?? data.series.slice(-1).map((s) => s.name)) : kind === 'line' ? data.series.map((s) => s.name) : []);
  const layers = stacked ? stackLayers(data) : [];
  const domain: Domain = stacked
    ? domainOf(layers.flatMap((l) => l.spans.flat()), true)
    : domainOf(
        data.series.flatMap((s) => s.values),
        kind !== 'line',
      );
  const y = (v: number) => scale(v, domain, H - PAD.b, PAD.t);
  const colorOf = (name: string) => ctx.colors[Math.max(0, data.series.findIndex((s) => s.name === name)) % ctx.colors.length] as string;
  const summary = `${p.title}: ${data.labels
    .map((l, i) => `${l} ${data.series.map((s) => ctx.fmt(s.values[i] ?? 0)).join(' / ')}`)
    .join(', ')}`;
  const slot = (W - PAD.l - PAD.r) / n;
  const barW = Math.min(36, slot * 0.7);
  const barSeries = data.series.filter((s) => !lineNames.has(s.name));
  const toneAt = (i: number): Tone | null => p.point_tones?.[i] ?? null;

  return (
    <figure className="m-0">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role={ctx.onMark ? 'group' : 'img'} aria-label={summary}>
        {/* y axis */}
        {[domain.lo, domain.hi].map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} stroke="currentColor" strokeOpacity="0.12" />
            <text x={PAD.l - 4} y={y(v) + 3} textAnchor="end" fontSize="9" fill="currentColor" fillOpacity="0.6">
              {shortNumber(v, ctx.locale)}
            </text>
          </g>
        ))}
        {domain.lo < 0 && domain.hi > 0 ? <line x1={PAD.l} x2={W - PAD.r} y1={y(0)} y2={y(0)} stroke="currentColor" strokeOpacity="0.3" /> : null}
        {/* x ticks */}
        {tickIndexes(n).map((i) => (
          <text key={i} x={bandCenter(i, n)} y={H - 6} textAnchor="middle" fontSize="9" fill="currentColor" fillOpacity="0.6">
            {data.labels[i]?.slice(0, 12)}
          </text>
        ))}

        {/* areas first, then bars, then lines */}
        {kind === 'area'
          ? data.series.map((s) => {
              const pts = s.values.flatMap((v, i): Array<[number, number]> => (v === null ? [] : [[bandCenter(i, n), y(v)]]));
              const base = pts.map((q): [number, number] => [q[0], y(Math.max(0, domain.lo))]);
              return <path key={s.name} d={areaPath(pts, base)} fill={colorOf(s.name)} fillOpacity="0.25" stroke={colorOf(s.name)} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />;
            })
          : null}
        {kind === 'stacked_area'
          ? layers.map((l) => {
              const top = l.spans.map((s, i): [number, number] => [bandCenter(i, n), y(s[1])]);
              const bottom = l.spans.map((s, i): [number, number] => [bandCenter(i, n), y(s[0])]);
              return <path key={l.name} d={areaPath(top, bottom)} fill={colorOf(l.name)} fillOpacity="0.55" stroke={colorOf(l.name)} strokeWidth="1" vectorEffect="non-scaling-stroke" />;
            })
          : null}
        {kind === 'stacked_bar'
          ? layers.map((l) =>
              l.spans.map((s, i) => (
                <rect key={`${l.name}-${i}`} x={bandCenter(i, n) - barW / 2} y={y(s[1])} width={barW} height={Math.max(0, y(s[0]) - y(s[1]))} fill={colorOf(l.name)} />
              )),
            )
          : null}
        {kind === 'combo'
          ? barSeries.map((s, k) =>
              s.values.map((v, i) => {
                if (v === null) return null;
                const w = barW / Math.max(1, barSeries.length);
                const x = bandCenter(i, n) - barW / 2 + k * w;
                const tone = k === 0 ? toneAt(i) : null;
                return (
                  <rect
                    key={`${s.name}-${i}`}
                    x={x}
                    y={Math.min(y(v), y(0))}
                    width={w}
                    height={Math.abs(y(0) - y(v))}
                    fill={tone ? ctx.tones[tone] : colorOf(s.name)}
                  />
                );
              }),
            )
          : null}
        {data.series
          .filter((s) => lineNames.has(s.name))
          .map((s) =>
            lineSegments(s.values, domain, n).map((pts, k) => (
              <polyline key={`${s.name}-${k}`} points={pts} fill="none" stroke={colorOf(s.name)} strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
            )),
          )}
        {kind === 'line'
          ? data.series.map((s) =>
              s.values.map((v, i) =>
                v === null || (n > 40 && !toneAt(i)) ? null : (
                  <circle key={`${s.name}-${i}`} cx={bandCenter(i, n)} cy={y(v)} r={toneAt(i) && s === data.series[0] ? 3.5 : 2} fill={toneAt(i) && s === data.series[0] ? ctx.tones[toneAt(i) as Tone] : colorOf(s.name)} />
                ),
              ),
            )
          : null}

        {/* notes: a small triangle under the x axis */}
        {data.labels.map((l, i) =>
          ctx.noted.has(l) ? (
            <path key={`note-${i}`} d={`M ${bandCenter(i, n) - 4} ${H - 1} L ${bandCenter(i, n) + 4} ${H - 1} L ${bandCenter(i, n)} ${H - 8} Z`} fill={ctx.colors[1] ?? '#16a34a'}>
              <title>{l}</title>
            </path>
          ) : null,
        )}

        {/* one hit target per category: tooltip, picked band, click */}
        {data.labels.map((l, i) => {
          const picked = ctx.picked(l);
          const vals = data.series.map((s) => `${s.name} ${ctx.fmt(s.values[i] ?? 0)}`).join(', ');
          const tone = toneAt(i);
          const label = `${l}: ${vals}${tone ? ` (${ctx.toneWord(tone)})` : ''}`;
          const interactive = !!ctx.onMark;
          return (
            <rect
              key={`hit-${i}`}
              x={PAD.l + i * slot}
              y={PAD.t}
              width={slot}
              height={H - PAD.t - PAD.b}
              fill={picked ? ctx.colors[0] : 'transparent'}
              fillOpacity={picked ? 0.18 : 0}
              stroke={picked ? ctx.colors[0] : 'none'}
              strokeOpacity="0.6"
              className={interactive ? 'cursor-pointer focus:outline-none focus-visible:stroke-current' : undefined}
              {...(interactive
                ? {
                    role: 'button',
                    tabIndex: 0,
                    'aria-pressed': picked,
                    'aria-label': label,
                    onClick: () => ctx.onMark?.({ label: l, value: data.series[0]?.values[i] ?? null, index: i }),
                    onKeyDown: (e: React.KeyboardEvent) => activateKey(e, () => ctx.onMark?.({ label: l, value: data.series[0]?.values[i] ?? null, index: i })),
                  }
                : {})}
            >
              <title>{label}</title>
            </rect>
          );
        })}
      </svg>
      {data.series.length > 1 || kind === 'combo' ? (
        <figcaption className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-ink-600 dark:text-ink-300">
          {data.series.map((s) => (
            <span key={s.name} className="inline-flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: colorOf(s.name) }} aria-hidden="true" />
              {s.name}
            </span>
          ))}
        </figcaption>
      ) : null}
    </figure>
  );
}
