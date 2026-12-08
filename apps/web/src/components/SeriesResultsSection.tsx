/**
 * Per-series results of a forecasting trial trained on many series (one per
 * product or store): how many series were trained, which were left out and
 * why, and each series' own scores. The trial's leaderboard metrics are the
 * average over these series.
 */

import { Layers } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SeriesResults } from '@/api/types';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { formatDecimal, formatInteger, formatPercent } from '@/i18n/format';

/** Rows shown before "show all". */
const FOLDED = 20;
/** Share of zero periods from which a series counts as intermittent (server: 0.3). */
const INTERMITTENT = 0.3;

/** The metrics worth a column: MASE first, then the scale-dependent ones. */
export function seriesMetricColumns(results: SeriesResults): string[] {
  const seen = new Set<string>();
  for (const r of results.rows) for (const k of Object.keys(r.metrics ?? {})) seen.add(k);
  return ['MASE', 'MAE', 'RMSE'].filter((m) => seen.has(m));
}

export function SeriesResultsSection({ results }: { results: SeriesResults }) {
  const { t } = useTranslation('runs');
  const [all, setAll] = useState(false);
  const metrics = seriesMetricColumns(results);
  const rows = all ? results.rows : results.rows.slice(0, FOLDED);
  return (
    <section data-testid="series-results">
      <h2 className="h-section mb-1 flex items-center gap-2">
        <Layers className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
        {t('trialDetail.series.title', { column: results.column })}
        <InfoTooltip label={t('trialDetail.series.aboutAria')}>{t('trialDetail.series.about')}</InfoTooltip>
      </h2>
      <p className="mb-3 text-[12.5px] text-ink-600 dark:text-ink-300">
        {t('trialDetail.series.summary', {
          trained: formatInteger(results.trained),
          total: formatInteger(results.total),
        })}
        {results.capped > 0 &&
          ` ${t('trialDetail.series.capped', {
            count: results.capped,
            cap: formatInteger(results.cap ?? 0),
          })}`}
        {results.too_short > 0 &&
          ` ${t('trialDetail.series.tooShort', { count: results.too_short })}`}
        {results.failed.length > 0 &&
          ` ${t('trialDetail.series.failed', { count: results.failed.length })}`}
        {results.intermittent > 0 &&
          ` ${t('trialDetail.series.intermittent', { count: results.intermittent })}`}
      </p>
      <div className="overflow-x-auto rounded-lg border border-[#ececef] dark:border-ink-800">
        <table className="w-full text-left text-xs">
          <thead className="bg-ink-50 dark:bg-ink-800">
            <tr>
              <th className="px-2.5 py-1.5 font-medium">{t('trialDetail.series.series')}</th>
              <th className="px-2.5 py-1.5 text-right font-medium">{t('trialDetail.series.points')}</th>
              <th className="px-2.5 py-1.5 text-right font-medium">{t('trialDetail.series.zeroShare')}</th>
              {metrics.map((m) => (
                <th key={m} className="px-2.5 py-1.5 text-right font-medium">
                  {m}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.series} className="border-t border-[#f1f1f3] dark:border-ink-800">
                <td className="max-w-[14rem] truncate px-2.5 py-1.5 font-mono" data-i18n-ignore>
                  {r.series}
                </td>
                <td className="px-2.5 py-1.5 text-right tabular-nums">{formatInteger(r.points)}</td>
                <td
                  className={`px-2.5 py-1.5 text-right tabular-nums ${
                    r.zero_share >= INTERMITTENT ? 'text-amber-700 dark:text-amber-400' : ''
                  }`}
                >
                  {formatPercent(r.zero_share, 0)}
                </td>
                {metrics.map((m) => (
                  <td key={m} className="px-2.5 py-1.5 text-right tabular-nums">
                    {typeof r.metrics?.[m] === 'number' ? formatDecimal(r.metrics[m], 3) : '—'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {results.rows.length > FOLDED && (
        <button
          type="button"
          className="mt-2 text-[12.5px] font-medium text-accent-700 hover:underline dark:text-accent-300"
          onClick={() => setAll((v) => !v)}
        >
          {all
            ? t('trialDetail.series.showFewer')
            : t('trialDetail.series.showAll', { count: results.rows.length })}
        </button>
      )}
    </section>
  );
}
