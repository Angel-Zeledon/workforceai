/**
 * The answer to "why did it change": the written summary (each sentence points
 * at the table row it comes from), the cascade from the old total to the new
 * one, and the table of segments. Association, not cause: it says so.
 */

import { useTranslation } from 'react-i18next';
import { Info, Sigma, TriangleAlert } from 'lucide-react';
import type { DriversAnalysis, DriversNarrative, DriversResult } from '@/api/types';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatInteger, formatNumber } from '@/i18n/format';
import { refRow, segmentLabel, signedNumber, signedPercent } from './drivers.helpers';

const GOOD = 'bg-success-500/80';
const BAD = 'bg-danger-500/80';

function amount(n: number): string {
  return formatNumber(n, { maximumFractionDigits: Math.abs(n) >= 100 ? 0 : 2 });
}

export function DriversResultView({
  result,
  idPrefix = 'drv',
}: {
  result: Pick<DriversResult, 'analysis' | 'narrative' | 'llm_fallback'>;
  idPrefix?: string;
}) {
  const { analysis: a, narrative, llm_fallback } = result;
  return (
    <div className="space-y-4">
      <Kpis a={a} />
      <BasisLine a={a} />
      {a.metric_definition ? <DefinitionLine a={a} /> : null}
      <NarrativeCard narrative={narrative} fallback={llm_fallback} idPrefix={idPrefix} />
      {a.pvm ? <PvmBridge a={a} pvm={a.pvm} /> : null}
      <Cascade a={a} />
      <SegmentTable a={a} idPrefix={idPrefix} />
      <Warnings a={a} />
    </div>
  );
}

function DefinitionLine({ a }: { a: DriversAnalysis }) {
  const { t } = useTranslation('data');
  const d = a.metric_definition;
  if (!d) return null;
  return (
    <p className="flex flex-wrap items-center gap-1 text-xs text-ink-700 dark:text-ink-200" data-testid="drivers-definition">
      <span data-i18n-ignore>
        {d.approved_by
          ? t('ask.metric.using', { name: d.name, version: d.version, by: d.approved_by })
          : t('ask.metric.usingNoApprover', { name: d.name, version: d.version })}
      </span>
      <HelpTip id="data.metricDefinition" />
    </p>
  );
}

function Kpis({ a }: { a: DriversAnalysis }) {
  const { t } = useTranslation('data');
  const up = a.totals.change > 0;
  const tiles = [
    { label: t('drivers.baseline'), sub: a.baseline.label, value: amount(a.totals.baseline), help: 'data.driversBaseline' as const },
    { label: t('drivers.current'), sub: a.current.label, value: amount(a.totals.current), help: 'data.driversCurrent' as const },
    {
      label: t('drivers.change'),
      sub: signedPercent(a.totals.pct_change),
      value: signedNumber(a.totals.change),
      tone: a.totals.change === 0 ? '' : up ? 'text-success-700 dark:text-success-500' : 'text-danger-700 dark:text-danger-500',
    },
  ];
  return (
    <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
      {tiles.map((x) => (
        <div key={x.label} className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
          <dt className="flex items-center gap-1 text-[12px] text-ink-500">
            {x.label}
            {x.help ? <HelpTip id={x.help} /> : null}
          </dt>
          <dd className={`mt-0.5 text-xl font-semibold tabular-nums ${x.tone ?? 'text-ink-900 dark:text-ink-50'}`}>{x.value}</dd>
          <dd className="text-[12px] text-ink-500">
            <span data-i18n-ignore>{x.sub}</span>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function BasisLine({ a }: { a: DriversAnalysis }) {
  const { t } = useTranslation('data');
  const kind = a.basis?.kind ?? 'custom';
  return (
    <p className="flex items-start gap-1.5 text-[12px] text-ink-600 dark:text-ink-300">
      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
      <span>
        {t(`drivers.basisUsed.${kind}`)} <span data-i18n-ignore>{a.baseline.label}</span>
      </span>
    </p>
  );
}

function PvmBridge({ a, pvm }: { a: DriversAnalysis; pvm: NonNullable<DriversAnalysis['pvm']> }) {
  const { t } = useTranslation('data');
  const parts = ['price', 'volume', 'mix', 'new', 'lost', 'residual'] as const;
  return (
    <section className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900" aria-label={t('drivers.pvm.title')}>
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('drivers.pvm.title')}
        <HelpTip id="data.driversPvm" />
      </h3>
      <p className="text-[12px] text-ink-500">{t('drivers.pvm.hint', { baseline: a.baseline.label, current: a.current.label })}</p>
      <table className="mt-2 w-full text-sm">
        <tbody>
          <tr>
            <th scope="row" className="py-1 text-left font-medium text-ink-900 dark:text-ink-50">{t('drivers.baseline')}</th>
            <td className="py-1 text-right tabular-nums">{amount(pvm.baseline)}</td>
          </tr>
          {parts.map((k) =>
            pvm[k] === 0 && k !== 'residual' ? null : (
              <tr key={k} className="border-t border-[#f1f1f3] dark:border-ink-800">
                <th scope="row" className="py-1 text-left font-normal text-ink-700 dark:text-ink-200">{t(`drivers.pvm.part.${k}`)}</th>
                <td className={`py-1 text-right tabular-nums ${pvm[k] > 0 ? 'text-success-700 dark:text-success-500' : pvm[k] < 0 ? 'text-danger-700 dark:text-danger-500' : ''}`}>
                  {signedNumber(pvm[k])}
                </td>
              </tr>
            ),
          )}
          <tr className="border-t border-[#f1f1f3] dark:border-ink-800">
            <th scope="row" className="py-1 text-left font-medium text-ink-900 dark:text-ink-50">{t('drivers.current')}</th>
            <td className="py-1 text-right tabular-nums">{amount(pvm.current)}</td>
          </tr>
        </tbody>
      </table>
      {pvm.products.length > 0 ? (
        <ul className="mt-2 space-y-0.5 text-[12px] text-ink-600 dark:text-ink-300">
          {pvm.products.map((p) => (
            <li key={p.product} className="flex justify-between gap-3">
              <span className="truncate" data-i18n-ignore>
                {p.product}
              </span>
              <span className="tabular-nums">
                {p.kind === 'moved'
                  ? t('drivers.pvm.productMoved', { price: signedNumber(p.price), volume: signedNumber(p.volume_mix) })
                  : `${t(`drivers.kind.${p.kind === 'unpriced' ? 'gone' : p.kind}`)} ${signedNumber(p.change)}`}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function NarrativeCard({
  narrative,
  fallback,
  idPrefix,
}: {
  narrative: DriversNarrative;
  fallback: DriversResult['llm_fallback'];
  idPrefix: string;
}) {
  const { t } = useTranslation('data');
  return (
    <section className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900" aria-label={t('drivers.summaryAria')}>
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('drivers.summary')}
        <span className="pill-neutral">{narrative.source === 'llm' ? t('drivers.byAi') : t('drivers.byTemplate')}</span>
        {narrative.source === 'llm' ? <HelpTip id="data.driversNarrated" /> : null}
      </h3>
      <ol className="mt-2 space-y-1.5 text-sm text-ink-800 dark:text-ink-100">
        {narrative.sentences.map((s, i) => (
          <li key={i} className="leading-relaxed">
            <span data-i18n-ignore>{s.text}</span>{' '}
            {s.refs.map((r) => {
              const row = refRow(r);
              return (
                <a
                  key={r}
                  href={row ? `#${idPrefix}-seg-${row}` : `#${idPrefix}-totals`}
                  className="ml-0.5 inline-flex items-center rounded border border-ink-200 px-1 text-[11px] text-ink-500 hover:text-accent-700 dark:border-ink-700"
                  aria-label={row ? t('drivers.sourceRow', { row }) : t('drivers.sourceTotals')}
                >
                  {row ? `#${row}` : <Sigma className="h-3 w-3" aria-hidden />}
                </a>
              );
            })}
          </li>
        ))}
      </ol>
      {fallback ? (
        <p className="mt-2 flex items-start gap-1.5 text-[12px] text-ink-500">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          {t(`drivers.fallback.${fallback}`)}
        </p>
      ) : null}
    </section>
  );
}

function Cascade({ a }: { a: DriversAnalysis }) {
  const { t } = useTranslation('data');
  const max = Math.max(1e-9, ...a.waterfall.filter((w) => w.kind === 'delta' || w.kind === 'other').map((w) => Math.abs(w.value)));
  return (
    <section className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900" aria-label={t('drivers.cascadeAria')}>
      <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('drivers.cascade')}</h3>
      <ul className="mt-2 space-y-1">
        {a.waterfall.map((w, i) => {
          const edge = w.kind === 'start' || w.kind === 'end';
          const label = w.kind === 'other' ? t('drivers.others') : w.label;
          return (
            <li key={i} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 text-[13px] sm:grid-cols-[minmax(0,14rem)_minmax(0,1fr)_auto]">
              <span className={`truncate ${edge ? 'font-medium text-ink-900 dark:text-ink-50' : 'text-ink-700 dark:text-ink-200'}`} title={label} data-i18n-ignore={w.kind !== 'other' || undefined}>
                {label}
              </span>
              <span className="order-3 col-span-2 sm:order-none sm:col-span-1" aria-hidden>
                {edge ? null : (
                  <span
                    className={`block h-2 rounded ${w.value >= 0 ? GOOD : BAD}`}
                    style={{ width: `${Math.max(2, (Math.abs(w.value) / max) * 100)}%` }}
                  />
                )}
              </span>
              <span className="text-right tabular-nums text-ink-800 dark:text-ink-100">
                {edge ? amount(w.value) : signedNumber(w.value)}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function SegmentTable({ a, idPrefix }: { a: DriversAnalysis; idPrefix: string }) {
  const { t } = useTranslation('data');
  const split = a.segments.some((s) => s.rate_effect !== undefined);
  return (
    <section className="rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
      <h3 id={`${idPrefix}-totals`} className="flex items-center gap-1.5 px-3.5 pt-3 text-sm font-semibold text-ink-900 dark:text-ink-50">
        <WithHelp id="data.driversSegment">{t('drivers.segments')}</WithHelp>
      </h3>
      <p className="px-3.5 text-[12px] text-ink-500">
        {t('drivers.segmentsHint', { rows: formatInteger(a.rows_considered), count: a.dimensions_used.length })}
      </p>
      {a.segments.length === 0 ? (
        <p className="px-3.5 py-3 text-sm text-ink-500">{t('drivers.noSegments')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="mt-2 w-full text-sm">
            <thead>
              <tr className="border-t border-[#f1f1f3] text-left text-[12px] text-ink-500 dark:border-ink-800">
                <th scope="col" className="px-3.5 py-1.5 font-medium">#</th>
                <th scope="col" className="px-2 py-1.5 font-medium">{t('drivers.segment')}</th>
                <th scope="col" className="px-2 py-1.5 text-right font-medium">{t('drivers.baseline')}</th>
                <th scope="col" className="px-2 py-1.5 text-right font-medium">{t('drivers.current')}</th>
                <th scope="col" className="px-2 py-1.5 text-right font-medium">{t('drivers.change')}</th>
                {split ? (
                  <>
                    <th scope="col" className="px-2 py-1.5 text-right font-medium">{t('drivers.fromValue')}</th>
                    <th scope="col" className="px-2 py-1.5 text-right font-medium">{t('drivers.fromWeight')}</th>
                  </>
                ) : null}
                <th scope="col" className="px-3.5 py-1.5 text-right font-medium">
                  <WithHelp id="data.driversShare">{t('drivers.share')}</WithHelp>
                </th>
              </tr>
            </thead>
            <tbody>
              {a.segments.map((s, i) => (
                <tr key={i} id={`${idPrefix}-seg-${i + 1}`} className="border-t border-[#f1f1f3] target:bg-accent-50 dark:border-ink-800 dark:target:bg-accent-500/10">
                  <td className="px-3.5 py-1.5 tabular-nums text-ink-500">{i + 1}</td>
                  <td className="px-2 py-1.5 text-ink-900 dark:text-ink-50">
                    <span data-i18n-ignore>{segmentLabel(s)}</span>
                    {s.kind !== 'moved' ? <span className="pill-neutral ml-1.5">{t(`drivers.kind.${s.kind}`)}</span> : null}
                  </td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{amount(s.baseline)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{amount(s.current)}</td>
                  <td className={`px-2 py-1.5 text-right tabular-nums ${s.change > 0 ? 'text-success-700 dark:text-success-500' : 'text-danger-700 dark:text-danger-500'}`}>
                    {signedNumber(s.change)}
                    {s.pct_change !== null ? <span className="ml-1 text-[11px] text-ink-500">{signedPercent(s.pct_change)}</span> : null}
                  </td>
                  {split ? (
                    <>
                      <td className="px-2 py-1.5 text-right tabular-nums">{signedNumber(s.rate_effect ?? 0)}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{signedNumber(s.mix_effect ?? 0)}</td>
                    </>
                  ) : null}
                  <td className="px-3.5 py-1.5 text-right tabular-nums">
                    {s.share_of_change === null ? '\u2014' : signedPercent(s.share_of_change).replace(/^[+-]/, '')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const KNOWN_WARNINGS = [
  'metric_missing_values',
  'dimension_skipped_many_values',
  'time_limit',
  'baseline_is_zero',
  'few_rows',
  'seasonal_repeat',
] as const;
type KnownWarning = (typeof KNOWN_WARNINGS)[number];

function Warnings({ a }: { a: DriversAnalysis }) {
  const { t } = useTranslation('data');
  const items = KNOWN_WARNINGS.filter((w: KnownWarning) => a.warnings.includes(w));
  return (
    <div className="space-y-1">
      {items.map((w) => (
        <p key={w} className="flex items-start gap-1.5 text-[12px] text-warn-700 dark:text-warn-500">
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          {t(`drivers.warning.${w}`)}
        </p>
      ))}
      <p className="flex items-start gap-1.5 text-[12px] text-ink-500">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
        {t('drivers.notCause')}
      </p>
    </div>
  );
}
