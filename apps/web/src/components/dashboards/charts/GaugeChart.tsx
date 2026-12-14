/** Gauge: a half-circle between `min` and `max` with the value in the middle. */
import type { PanelResult } from '@/api/dashboardTypes';
import { gaugeArc, gaugeFraction } from '@/components/dashboards/charts/geometry';
import { TONE_GLYPH, type ChartCtx } from '@/components/dashboards/charts/ctx';

export function GaugeChart({ p, ctx }: { p: PanelResult; ctx: ChartCtx }) {
  const min = p.min ?? 0;
  const max = p.max ?? 100;
  const f = gaugeFraction(p.value, min, max);
  const tone = p.tone ?? null;
  const color = tone ? ctx.tones[tone] : (ctx.colors[0] as string);
  const text = typeof p.value === 'number' ? ctx.fmt(p.value) : '-';
  const summary = `${p.title}: ${text} (${ctx.fmt(min)} - ${ctx.fmt(max)})${tone ? `, ${ctx.toneWord(tone)}` : ''}`;
  return (
    <figure role="img" aria-label={summary} className="m-0 text-center">
      <svg viewBox="0 0 200 120" className="mx-auto h-auto w-full max-w-[16rem]" aria-hidden="true">
        <path d={gaugeArc(1)} fill="none" stroke="currentColor" strokeOpacity="0.15" strokeWidth="16" strokeLinecap="round" />
        {f > 0 ? <path d={gaugeArc(f)} fill="none" stroke={color} strokeWidth="16" strokeLinecap="round" /> : null}
        <text x="100" y="96" textAnchor="middle" fontSize="26" fontWeight="600" fill="currentColor">
          {text}
        </text>
        <text x="20" y="116" textAnchor="middle" fontSize="10" fill="currentColor" fillOpacity="0.6">
          {ctx.fmt(min)}
        </text>
        <text x="180" y="116" textAnchor="middle" fontSize="10" fill="currentColor" fillOpacity="0.6">
          {ctx.fmt(max)}
        </text>
      </svg>
      {tone ? (
        <figcaption className="text-xs font-medium" style={{ color }}>
          <span aria-hidden="true">{TONE_GLYPH[tone]} </span>
          {ctx.toneWord(tone)}
        </figcaption>
      ) : null}
    </figure>
  );
}
