/**
 * Gains in plain words for a classifier: if you act on the rows it scores
 * highest, how many of the real cases do you reach, how much better than at
 * random, and do its probabilities mean what they say (calibration)?
 * Measured on the holdout (the most recent rows for an out-of-time run).
 */
import { useQuery } from '@tanstack/react-query';
import { Target } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatDecimal, formatInteger, formatPercent } from '@/i18n/format';
import { CALIBRATION_GAP_WARN, type TrialGains } from './gainsTypes';

const TH = 'px-2 py-1.5 text-left text-[11.5px] font-medium text-ink-500 dark:text-ink-400';
const TD = 'px-2 py-1.5 font-mono text-[12.5px] tabular-nums text-ink-800 dark:text-ink-100';

export function GainsSummary({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('runs');
  const q = useQuery<TrialGains, Error>({
    queryKey: ['runs', runId, 'trials', trialId, 'gains'],
    queryFn: () => runsApi.trialGains(runId, trialId),
    staleTime: 60_000,
    retry: false,
  });
  if (q.isError || (q.data && q.data.groups.length === 0)) return null;
  const g = q.data;
  const top = g ? g.groups[0] : undefined;
  const gap = g?.calibration_gap ?? null;
  return (
    <Card
      className="mb-4"
      header={
        <>
          <Target className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <WithHelp id="terms.lift">{t('gains.title')}</WithHelp>
        </>
      }
    >
      {!g || !top ? (
        <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('gains.loading')}</p>
      ) : (
        <div className="space-y-3">
          <p className="text-[13px] text-ink-800 dark:text-ink-100">
            {t('gains.headline', {
              share: formatPercent(top.share_to, 0),
              captured: formatPercent(top.captured, 0),
              positive: g.positive_class,
              lift: formatDecimal(top.lift, 1),
            })}
          </p>
          <div className="-mx-1 overflow-x-auto">
            <table className="w-full min-w-[22rem]">
              <thead>
                <tr>
                  <th className={TH}>{t('gains.colTop')}</th>
                  <th className={TH}>{t('gains.colFound')}</th>
                  <th className={TH}>{t('gains.colLift')}</th>
                  <th className={TH}>{t('gains.colSays')}</th>
                  <th className={TH}>{t('gains.colReally')}</th>
                </tr>
              </thead>
              <tbody>
                {g.groups.map((row) => (
                  <tr key={row.share_to} className="border-t border-[#f1f1f3] dark:border-ink-800">
                    <td className={TD}>{formatPercent(row.share_to, 0)}</td>
                    <td className={TD}>{formatPercent(row.captured, 0)}</td>
                    <td className={TD}>{row.lift == null ? '-' : `${formatDecimal(row.lift, 1)}×`}</td>
                    <td className={TD}>{formatPercent(row.mean_score, 0)}</td>
                    <td className={TD}>{formatPercent(row.rate, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {gap != null && (
            <p
              className={`flex items-start gap-1.5 text-[12.5px] ${
                gap > CALIBRATION_GAP_WARN
                  ? 'text-warn-700 dark:text-warn-500'
                  : 'text-ink-600 dark:text-ink-300'
              }`}
            >
              <span>
                {t(gap > CALIBRATION_GAP_WARN ? 'gains.calibrationOff' : 'gains.calibrationOk', {
                  points: formatDecimal(gap * 100, 1),
                })}
              </span>
              <HelpTip id="terms.calibration" />
            </p>
          )}
          <p className="text-[11.5px] text-ink-500 dark:text-ink-400">
            {g.holdout_period
              ? t('gains.measuredRecent', {
                  rows: formatInteger(g.rows),
                  from: g.holdout_period.test_from,
                  to: g.holdout_period.test_to,
                })
              : t('gains.measured', { rows: formatInteger(g.rows) })}
          </p>
        </div>
      )}
    </Card>
  );
}
