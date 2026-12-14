/** Funnel: one centred bar per step, width relative to the first step, with the share of the first and of the previous step. */
import type { PanelResult } from '@/api/dashboardTypes';
import { funnelWidths } from '@/components/dashboards/charts/geometry';
import { activateKey, TONE_GLYPH, type ChartCtx } from '@/components/dashboards/charts/ctx';

function pct(v: number | null | undefined, locale: string): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '-';
  return new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }).format(v);
}

export function FunnelChart({ p, ctx, words }: { p: PanelResult; ctx: ChartCtx; words: { first: string; prev: string } }) {
  const steps = p.steps ?? [];
  if (!steps.length) return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  const widths = funnelWidths(steps);
  const summary = `${p.title}: ${steps.map((s) => `${s.label} ${ctx.fmt(s.value)} (${pct(s.pct_first, ctx.locale)})`).join(', ')}`;
  return (
    <ol role={ctx.onMark ? 'list' : 'img'} aria-label={summary} className="space-y-1.5">
      {steps.map((s, i) => {
        const tone = p.point_tones?.[i] ?? null;
        const act = () => ctx.onMark?.({ label: s.label, value: s.value, index: i });
        return (
          <li
            key={`${s.label}-${i}`}
            className={`text-sm ${ctx.picked(s.label) ? 'rounded bg-ink-100 dark:bg-ink-800' : ''}`}
            {...(ctx.onMark ? { role: 'button', tabIndex: 0, 'aria-pressed': ctx.picked(s.label), onClick: act, onKeyDown: (e: React.KeyboardEvent) => activateKey(e, act), className: `cursor-pointer text-sm ${ctx.picked(s.label) ? 'rounded bg-ink-100 dark:bg-ink-800' : ''}` } : {})}
          >
            <div className="flex justify-between gap-2">
              <span className="truncate">{s.label}</span>
              <span className="tabular-nums">
                {tone ? <span aria-hidden="true" className="mr-1" style={{ color: ctx.tones[tone] }}>{TONE_GLYPH[tone]}</span> : null}
                {ctx.fmt(s.value)}
                {tone ? <span className="sr-only"> ({ctx.toneWord(tone)})</span> : null}
              </span>
            </div>
            <div className="h-5 rounded bg-ink-100 dark:bg-ink-800">
              <div className="mx-auto h-5 rounded" style={{ width: `${((widths[i] ?? 0) * 100).toFixed(1)}%`, background: tone ? ctx.tones[tone] : (ctx.colors[i % ctx.colors.length] as string) }} />
            </div>
            <div className="flex gap-3 text-xs text-ink-500">
              <span>{`${pct(s.pct_first, ctx.locale)} ${words.first}`}</span>
              {i > 0 ? <span>{`${pct(s.pct_prev, ctx.locale)} ${words.prev}`}</span> : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
