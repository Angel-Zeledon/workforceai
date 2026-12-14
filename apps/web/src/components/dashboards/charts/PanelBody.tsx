/** The body of a panel by kind: number, gauge, table, text and every chart. */
import { useTranslation } from 'react-i18next';
import type { PanelResult, Tone } from '@/api/dashboardTypes';
import { formatValue } from '@/components/dashboards/dashboards.helpers';
import { activateKey, TONE_GLYPH, type ChartCtx } from '@/components/dashboards/charts/ctx';
import { BarList, PieChart } from '@/components/dashboards/charts/BarList';
import { FunnelChart } from '@/components/dashboards/charts/FunnelChart';
import { GaugeChart } from '@/components/dashboards/charts/GaugeChart';
import { HeatChart } from '@/components/dashboards/charts/HeatChart';
import { MapChart } from '@/components/dashboards/charts/MapChart';
import { ScatterChart } from '@/components/dashboards/charts/ScatterChart';
import { SeriesChart } from '@/components/dashboards/charts/SeriesChart';

function ToneMark({ tone, ctx }: { tone: Tone; ctx: ChartCtx }) {
  return (
    <>
      <span aria-hidden="true" className="mr-1 font-semibold" style={{ color: ctx.tones[tone] }}>
        {TONE_GLYPH[tone]}
      </span>
      <span className="sr-only">({ctx.toneWord(tone)})</span>
    </>
  );
}

function Table({ p, ctx }: { p: PanelResult; ctx: ChartCtx }) {
  const { t } = useTranslation('dashboards');
  const cols = p.columns ?? [];
  const rows = p.rows ?? [];
  if (!rows.length) return <p className="text-sm text-ink-500">{t('noRows')}</p>;
  const clickIdx = p.click ? cols.indexOf(p.click.column) : -1;
  return (
    <div className="max-h-72 overflow-auto" tabIndex={0} role="group" aria-label={p.title || undefined}>
      <table className="w-full text-sm">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c} scope="col" className="border-b border-ink-200 px-2 py-1 text-left font-medium text-ink-500 dark:border-ink-700">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const label = clickIdx >= 0 ? String(r[clickIdx] ?? '') : '';
            return (
              <tr key={i} className={ctx.onMark && clickIdx >= 0 && ctx.picked(label) ? 'bg-ink-100 dark:bg-ink-800' : ''}>
                {r.map((v, k) => {
                  const tone = p.cell_tones?.[i]?.[k] ?? null;
                  const text = typeof v === 'number' ? formatValue(v, null, null, ctx.locale) : String(v ?? '-');
                  return (
                    <td
                      key={k}
                      className={`border-b border-ink-100 px-2 py-1 dark:border-ink-800 ${p.kinds?.[cols[k] ?? ''] === 'numeric' ? 'text-right tabular-nums' : ''}`}
                      style={tone ? { background: `${ctx.tones[tone]}22` } : undefined}
                    >
                      {tone ? <ToneMark tone={tone} ctx={ctx} /> : null}
                      {ctx.onMark && k === clickIdx ? (
                        <button type="button" aria-pressed={ctx.picked(label)} className="text-left underline-offset-2 hover:underline" onClick={() => ctx.onMark?.({ label, value: null, index: i })} onKeyDown={(e) => activateKey(e, () => ctx.onMark?.({ label, value: null, index: i }))}>
                          {text}
                        </button>
                      ) : (
                        text
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Kpi({ p, ctx }: { p: PanelResult; ctx: ChartCtx }) {
  const text = formatValue(p.value, p.unit, p.currency, ctx.locale);
  const tone = p.tone ?? null;
  return (
    <p className="text-3xl font-semibold tabular-nums" style={tone ? { color: ctx.tones[tone] } : undefined} aria-label={`${p.title}: ${text}${tone ? ` (${ctx.toneWord(tone)})` : ''}`}>
      {tone ? (
        <span aria-hidden="true" className="mr-1 text-xl">
          {TONE_GLYPH[tone]}
        </span>
      ) : null}
      {text}
    </p>
  );
}

export function PanelBody({ p, ctx }: { p: PanelResult; ctx: ChartCtx }) {
  const { t } = useTranslation('dashboardsDepth');
  const truncated = t('truncatedMarks');
  switch (p.kind) {
    case 'text':
      return <p className="whitespace-pre-wrap text-sm">{p.text}</p>;
    case 'kpi':
      return <Kpi p={p} ctx={ctx} />;
    case 'gauge':
      return <GaugeChart p={p} ctx={ctx} />;
    case 'table':
      return <Table p={p} ctx={ctx} />;
    case 'bar':
      return <BarList p={p} ctx={ctx} />;
    case 'pie':
      return <PieChart p={p} ctx={ctx} />;
    case 'line':
    case 'area':
    case 'stacked_bar':
    case 'stacked_area':
    case 'combo':
      return <SeriesChart p={p} kind={p.kind} ctx={ctx} />;
    case 'scatter':
      return <ScatterChart p={p} ctx={ctx} truncatedNote={truncated} />;
    case 'heatmap':
    case 'retention':
      return <HeatChart p={p} ctx={ctx} truncatedNote={truncated} />;
    case 'funnel':
      return <FunnelChart p={p} ctx={ctx} words={{ first: t('funnel.ofFirst'), prev: t('funnel.ofPrev') }} />;
    case 'map':
      return (
        <MapChart
          p={p}
          ctx={ctx}
          words={{ unmatched: t('map.unmatched', { count: p.unmatched ?? 0 }), low: t('map.low'), high: t('map.high'), loading: t('map.loading'), failed: t('map.failed') }}
        />
      );
    default:
      return <p className="text-sm text-ink-500">{ctx.noRows}</p>;
  }
}
