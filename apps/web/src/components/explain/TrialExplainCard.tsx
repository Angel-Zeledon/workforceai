/** Stored explainability of a trial: permutation importance on the holdout, the overfit signal, a SHAP note. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { trialInsightsApi } from '@/api/trialInsights';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatDecimal } from '@/i18n/format';

const TOP = 10;

export function TrialExplainCard({ trialId }: { trialId: string }) {
  const { t } = useTranslation('runs');
  const q = useQuery({
    queryKey: ['trial-explain', trialId],
    queryFn: () => trialInsightsApi.explain(trialId),
    retry: false,
  });
  if (q.isPending) return null;
  const d = q.data;
  const rows = (d?.importance ?? []).slice(0, TOP);
  const max = Math.max(...rows.map((r) => Math.abs(r.mean)), 1e-9);
  const of = d?.overfit as { metric?: string; train?: number; holdout?: number; flagged?: boolean } | null | undefined;
  return (
    <Card
      header={<WithHelp id="runs.trialExplain">{t('trialExplain.title')}</WithHelp>}
    >
      {q.error ? (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">{errorMessage(q.error)}</p>
      ) : !d ? (
        <p className="text-sm text-ink-500">{t('trialExplain.none')}</p>
      ) : d.status !== 'ok' ? (
        <p className="text-sm text-ink-500">{t(`trialExplain.state.${d.status === 'failed' ? 'failed' : 'skipped'}`)}</p>
      ) : (
        <div className="space-y-3 text-sm">
          <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('trialExplain.lead')}</p>
          <ul className="space-y-1" aria-label={t('trialExplain.title')}>
            {rows.map((r) => (
              <li key={r.column} className="grid grid-cols-[10rem_1fr_9rem] items-center gap-2">
                <span className="truncate font-mono text-xs" title={r.column}>{r.column}</span>
                <span className="h-2 rounded bg-ink-100 dark:bg-ink-800" aria-hidden>
                  <span
                    className="block h-2 rounded bg-accent-500"
                    style={{ width: `${Math.max(2, (Math.max(r.mean, 0) / max) * 100)}%` }}
                  />
                </span>
                <span className="text-right font-mono text-xs">
                  {formatDecimal(r.mean, 3)} ± {formatDecimal(r.std, 3)}
                </span>
              </li>
            ))}
          </ul>
          {of && typeof of.train === 'number' && typeof of.holdout === 'number' && (
            <p className={of.flagged ? 'text-amber-700 dark:text-amber-400' : ''}>
              {t(of.flagged ? 'trialExplain.overfitFlag' : 'trialExplain.overfitOk', {
                metric: of.metric ?? '',
                train: formatDecimal(of.train, 3),
                holdout: formatDecimal(of.holdout, 3),
              })}{' '}
              <HelpTip id="runs.trialOverfit" />
            </p>
          )}
          {d.shap != null && <p className="text-xs text-ink-500">{t('trialExplain.shapNote')}</p>}
        </div>
      )}
    </Card>
  );
}
