/** The stable fairness summary of a model version (schema mymlflow.fairness.summary): what reports and evidence packs read. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { saveBlob } from '@/api/downloads';
import { errorMessage } from '@/api/errors';
import { trialInsightsApi, type FairnessSummaryAttr } from '@/api/trialInsights';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatDateTime, formatDecimal } from '@/i18n/format';

const KNOWN = ['flag', 'inconclusive', 'ok', 'insufficient', 'not_assessed'];

function Attrs({ title, attrs }: { title: string; attrs: FairnessSummaryAttr[] }) {
  const { t } = useTranslation('runs');
  const text = t as unknown as (k: string, o?: Record<string, unknown>) => string;
  if (!attrs.length) return null;
  return (
    <div>
      <h4 className="text-xs font-medium uppercase tracking-wide text-ink-500">{title}</h4>
      <ul className="mt-1 space-y-0.5">
        {attrs.map((a, i) => (
          <li key={`${a.column}-${i}`} className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs">{a.column}</span>
            <span className="pill-neutral">{text(`fairnessSummary.value.${a.status ?? a.overall ?? 'not_assessed'}`)}</span>
            {typeof a.min_air === 'number' && (
              <span className="text-xs text-ink-500">{t('fairnessSummary.air', { value: formatDecimal(a.min_air, 2) })}</span>
            )}
            {a.flags && a.flags.length > 0 && (
              <span className="text-xs text-ink-500">{t('fairnessSummary.flags', { count: a.flags.length })}</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function FairnessSummaryCard({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('runs');
  const text = t as unknown as (k: string, o?: Record<string, unknown>) => string;
  const q = useQuery({
    queryKey: ['fairness-summary', runId, trialId],
    queryFn: () => trialInsightsApi.fairnessSummary(runId, trialId),
    retry: false,
  });
  const s = q.data;
  const a = s?.assessments;
  return (
    <Card header={<WithHelp id="runs.fairnessSummary">{t('fairnessSummary.title')}</WithHelp>}>
      {q.error ? (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">{errorMessage(q.error)}</p>
      ) : s && a ? (
        <div className="space-y-3 text-sm">
          <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('fairnessSummary.lead')}</p>
          <p>
            {t('fairnessSummary.overall')}{' '}
            <span className="pill-neutral">{text(`fairnessSummary.value.${KNOWN.includes(s.status) ? s.status : 'not_assessed'}`)}</span>{' '}
            <HelpTip id="runs.fairnessSummaryStatus" />
            <span className="ml-2 text-xs text-ink-500">{t('fairnessSummary.generated', { date: formatDateTime(s.generated_at) })}</span>
          </p>
          <Attrs title={t('fairnessSummary.parity')} attrs={a.group_parity?.attributes ?? []} />
          <Attrs title={t('fairnessSummary.decision')} attrs={a.decision_level?.attributes ?? []} />
          {a.monitoring && (
            <div>
              <h4 className="text-xs font-medium uppercase tracking-wide text-ink-500">{t('fairnessSummary.monitoring')}</h4>
              <p>
                {t('fairnessSummary.monitoringLine', {
                  status: text(`fairnessSummary.value.${a.monitoring.status}`),
                  count: a.monitoring.checks_stored,
                })}
              </p>
              <ul className="mt-1 flex flex-wrap gap-1.5">
                {a.monitoring.history.map((h, i) => (
                  <li key={i} className="pill-neutral" title={h.at ? formatDateTime(h.at) : ''}>
                    {text(`fairnessSummary.value.${h.status}`)} · {h.n_flags}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {!a.group_parity && !a.decision_level && !a.monitoring && (
            <p className="text-ink-500">{t('fairnessSummary.empty')}</p>
          )}
          {s.advisory.length > 0 && (
            <ul className="list-disc pl-5">
              {s.advisory.map((k) => <li key={k}>{text(`fairnessSummary.advisory.${k}`)}</li>)}
            </ul>
          )}
          <p className="text-xs text-ink-500">
            {s.limitations.map((k) => text(`fairnessSummary.limit.${k}`)).join(' ')}
          </p>
          <Button
            onClick={() =>
              saveBlob(new Blob([JSON.stringify(s, null, 2)], { type: 'application/json' }), `fairness-summary-${trialId.slice(0, 8)}.json`)
            }
          >
            {t('fairnessSummary.download')}
          </Button>
        </div>
      ) : null}
    </Card>
  );
}
