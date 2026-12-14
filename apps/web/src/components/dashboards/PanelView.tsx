/** One computed dashboard panel: number, table, bar / line / pie (small SVG, no chart library) or text. */
import { useTranslation } from 'react-i18next';
import type { PanelResult } from '@/api/dashboardTypes';
import { localizeCode } from '@/api/errors';
import { barsOf, formatValue, linePoints, pieSlices } from '@/components/dashboards/dashboards.helpers';

const PALETTE = ['#2563eb', '#16a34a', '#d97706', '#9333ea', '#dc2626', '#0891b2', '#db2777', '#65a30d', '#7c3aed', '#ea580c', '#0d9488', '#4b5563'];

/** Panel error `{code, params}` as one translated sentence (the code itself when this build has no text). */
function errorSentence(p: PanelResult): string {
  return localizeCode(p.error?.code, p.error?.params, p.error?.code) ?? '';
}

function Table({ p, locale }: { p: PanelResult; locale: string }) {
  const { t } = useTranslation('dashboards');
  const cols = p.columns ?? [];
  const rows = p.rows ?? [];
  if (!rows.length) return <p className="text-sm text-ink-500">{t('noRows')}</p>;
  return (
    <div className="max-h-72 overflow-auto">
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
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((v, k) => (
                <td
                  key={k}
                  className={`border-b border-ink-100 px-2 py-1 dark:border-ink-800 ${p.kinds?.[cols[k] ?? ''] === 'numeric' ? 'text-right tabular-nums' : ''}`}
                >
                  {typeof v === 'number' ? formatValue(v, null, null, locale) : String(v ?? '-')}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Chart({ p, locale }: { p: PanelResult; locale: string }) {
  const { t } = useTranslation('dashboards');
  const bars = barsOf(p);
  if (!bars.length) return <p className="text-sm text-ink-500">{t('noRows')}</p>;
  const fmt = (v: number) => formatValue(v, p.unit, p.currency, locale);
  const summary = `${p.title}: ${bars.map((b) => `${b.label} ${fmt(b.value)}`).join(', ')}`;
  if (p.kind === 'bar') {
    return (
      <ul role="img" aria-label={summary} className="space-y-1.5">
        {bars.map((b) => (
          <li key={b.label} className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_auto] items-center gap-2 text-sm">
            <span className="truncate" title={b.label}>
              {b.label}
            </span>
            <span className="h-3 rounded bg-ink-100 dark:bg-ink-800">
              <svg viewBox="0 0 100 10" preserveAspectRatio="none" className="block h-3 w-full" aria-hidden="true">
                <rect x="0" y="0" width={Math.max(0.5, b.pct)} height="10" rx="1" fill={PALETTE[0]} />
              </svg>
            </span>
            <span className="tabular-nums">{fmt(b.value)}</span>
          </li>
        ))}
      </ul>
    );
  }
  if (p.kind === 'line') {
    const pts = linePoints(bars, 300, 100);
    return (
      <figure role="img" aria-label={summary}>
        {pts ? (
          <svg viewBox="0 0 300 100" className="h-32 w-full" aria-hidden="true">
            <polyline points={pts} fill="none" stroke={PALETTE[0]} strokeWidth="2" vectorEffect="non-scaling-stroke" />
          </svg>
        ) : (
          <p className="text-2xl font-semibold tabular-nums">{fmt(bars[0]?.value ?? 0)}</p>
        )}
        <figcaption className="mt-1 flex justify-between text-xs text-ink-500">
          <span>{bars[0]?.label}</span>
          <span>{bars[bars.length - 1]?.label}</span>
        </figcaption>
      </figure>
    );
  }
  const slices = pieSlices(bars);
  return (
    <div role="img" aria-label={summary} className="flex flex-wrap items-center gap-4">
      <svg viewBox="0 0 100 100" className="h-32 w-32 shrink-0" aria-hidden="true">
        {slices.map((s, i) => (
          <path key={s.label} d={s.path} fill={PALETTE[i % PALETTE.length]} stroke="white" strokeWidth="0.5" />
        ))}
      </svg>
      <ul className="min-w-0 flex-1 space-y-1 text-sm">
        {slices.map((s, i) => (
          <li key={s.label} className="flex items-center gap-2">
            <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: PALETTE[i % PALETTE.length] }} aria-hidden="true" />
            <span className="truncate">{s.label}</span>
            <span className="ml-auto tabular-nums">{Math.round(s.fraction * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function PanelView({ panel, locale }: { panel: PanelResult; locale: string }) {
  const { t } = useTranslation('dashboards');
  let body;
  if (panel.error) {
    body = (
      <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
        <span className="block font-medium">{t('panelFailed')}</span>
        <span className="block text-ink-600 dark:text-ink-300">{errorSentence(panel)}</span>
      </p>
    );
  } else if (panel.kind === 'text') {
    body = <p className="whitespace-pre-wrap text-sm">{panel.text}</p>;
  } else if (panel.kind === 'kpi') {
    body = (
      <p className="text-3xl font-semibold tabular-nums" aria-label={`${panel.title}: ${formatValue(panel.value, panel.unit, panel.currency, locale)}`}>
        {formatValue(panel.value, panel.unit, panel.currency, locale)}
      </p>
    );
  } else if (panel.kind === 'table') {
    body = <Table p={panel} locale={locale} />;
  } else {
    body = <Chart p={panel} locale={locale} />;
  }
  return (
    <section
      aria-label={panel.title || undefined}
      data-panel={panel.id}
      className="min-w-0 rounded-xl border border-ink-200 bg-white p-4 dark:border-ink-700 dark:bg-ink-900"
    >
      {panel.title ? <h3 className="mb-2 text-sm font-medium text-ink-500 dark:text-ink-400">{panel.title}</h3> : null}
      {body}
      {!panel.error && panel.skipped_filters?.length ? (
        <p className="mt-2 text-xs text-ink-500">{t('skipped', { filters: panel.skipped_filters.join(', ') })}</p>
      ) : null}
      {!panel.error && panel.metric ? (
        <p className="mt-1 text-xs text-ink-400">{t('metricUsed', { name: panel.metric.name, version: panel.metric.version })}</p>
      ) : null}
      {!panel.error && panel.truncated_input ? <p className="mt-1 text-xs text-ink-400">{t('truncated')}</p> : null}
    </section>
  );
}
