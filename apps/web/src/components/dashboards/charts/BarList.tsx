/** Horizontal bars (one row per category, the first series) and the pie: both are lists of buttons when marks do something. */
import type { PanelResult, Tone } from '@/api/dashboardTypes';
import { barsOf, pieSlices } from '@/components/dashboards/dashboards.helpers';
import { activateKey, TONE_GLYPH, type ChartCtx } from '@/components/dashboards/charts/ctx';

export function BarList({ p, ctx }: { p: PanelResult; ctx: ChartCtx }) {
  const bars = barsOf(p);
  if (!bars.length) return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  const summary = `${p.title}: ${bars.map((b) => `${b.label} ${ctx.fmt(b.value)}`).join(', ')}`;
  return (
    <ul role={ctx.onMark ? 'list' : 'img'} aria-label={summary} className="space-y-1.5">
      {bars.map((b, i) => {
        const tone: Tone | null = p.point_tones?.[i] ?? null;
        const picked = ctx.picked(b.label);
        const act = () => ctx.onMark?.({ label: b.label, value: b.value, index: i });
        return (
          <li
            key={`${b.label}-${i}`}
            className={`grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_auto] items-center gap-2 rounded text-sm ${picked ? 'bg-ink-100 dark:bg-ink-800' : ''} ${ctx.onMark ? 'cursor-pointer focus-visible:outline focus-visible:outline-2' : ''}`}
            {...(ctx.onMark
              ? { role: 'button', tabIndex: 0, 'aria-pressed': picked, 'aria-label': `${b.label}: ${ctx.fmt(b.value)}${tone ? ` (${ctx.toneWord(tone)})` : ''}`, onClick: act, onKeyDown: (e: React.KeyboardEvent) => activateKey(e, act) }
              : {})}
          >
            <span className="truncate" title={b.label}>
              {ctx.noted.has(b.label) ? <span aria-hidden="true">▸ </span> : null}
              {b.label}
            </span>
            <span className="h-3 rounded bg-ink-100 dark:bg-ink-800">
              <svg viewBox="0 0 100 10" preserveAspectRatio="none" className="block h-3 w-full" aria-hidden="true">
                <rect x="0" y="0" width={Math.max(0.5, b.pct)} height="10" rx="1" fill={tone ? ctx.tones[tone] : (ctx.colors[0] as string)} />
              </svg>
            </span>
            <span className="tabular-nums">
              {tone ? <span aria-hidden="true" className="mr-1" style={{ color: ctx.tones[tone] }}>{TONE_GLYPH[tone]}</span> : null}
              {ctx.fmt(b.value)}
              {tone ? <span className="sr-only"> ({ctx.toneWord(tone)})</span> : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function PieChart({ p, ctx }: { p: PanelResult; ctx: ChartCtx }) {
  const bars = barsOf(p);
  if (!bars.length) return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  const slices = pieSlices(bars);
  const summary = `${p.title}: ${bars.map((b) => `${b.label} ${ctx.fmt(b.value)}`).join(', ')}`;
  const col = (i: number) => ctx.colors[i % ctx.colors.length] as string;
  return (
    <div role={ctx.onMark ? 'group' : 'img'} aria-label={summary} className="flex flex-wrap items-center gap-4">
      <svg viewBox="0 0 100 100" className="h-32 w-32 shrink-0" aria-hidden="true">
        {slices.map((s, i) => (
          <path key={s.label} d={s.path} fill={col(i)} stroke={ctx.picked(s.label) ? 'currentColor' : 'white'} strokeWidth={ctx.picked(s.label) ? 2 : 0.5} />
        ))}
      </svg>
      <ul className="min-w-0 flex-1 space-y-1 text-sm">
        {slices.map((s, i) => {
          const act = () => ctx.onMark?.({ label: s.label, value: s.value, index: i });
          const inner = (
            <>
              <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: col(i) }} aria-hidden="true" />
              <span className="truncate">{s.label}</span>
              <span className="ml-auto tabular-nums">{Math.round(s.fraction * 100)}%</span>
            </>
          );
          return (
            <li key={s.label}>
              {ctx.onMark ? (
                <button type="button" aria-pressed={ctx.picked(s.label)} onClick={act} className="flex w-full items-center gap-2 rounded text-left hover:bg-ink-100 dark:hover:bg-ink-800">
                  {inner}
                </button>
              ) : (
                <span className="flex items-center gap-2">{inner}</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
