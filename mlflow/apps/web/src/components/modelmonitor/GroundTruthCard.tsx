/** How to send the real answers for past predictions, and how many arrived. */
import { useQuery } from '@tanstack/react-query';
import { Copy } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { modelMonitorApi } from '@/api/modelMonitor';
import { Button } from '@/components/ui/Button';
import { CodeBox } from '@/components/ui/CodeBox';
import { formatDate, formatDateTime, formatNumber, formatPercent } from '@/i18n/format';
import { groundTruthSnippet, groundTruthUrl } from './modelMonitor.helpers';
import { copyText } from '@/lib/copyText';

export function GroundTruthCard({ deploymentId, predictUrl, maxPerCall }: { deploymentId: string; predictUrl?: string; maxPerCall: number }) {
  const { t } = useTranslation('modelmonitor');
  const [copied, setCopied] = useState(false);
  const summary = useQuery({
    queryKey: ['model-monitor', deploymentId, 'ground-truth'],
    queryFn: () => modelMonitorApi.groundTruthSummary(deploymentId),
    refetchInterval: 60_000,
  });
  const snippet = groundTruthSnippet(groundTruthUrl(predictUrl, deploymentId));
  const copy = () => {
    void copyText(snippet).then((ok) => {
      setCopied(ok);
      setTimeout(() => setCopied(false), 2000);
    });
  };
  const s = summary.data;
  return (
    <div className="space-y-3" data-testid="ground-truth">
      <p className="max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('truth.lead')}</p>
      <ul className="max-w-prose list-disc space-y-1 pl-5 text-[12.5px] text-ink-600 dark:text-ink-300">
        <li>{t('truth.idFormat')}</li>
        <li>{t('truth.ownId')}</li>
        <li>{t('truth.first50')}</li>
        <li>{t('truth.perCall', { max: formatNumber(maxPerCall) })}</li>
      </ul>
      <div className="relative">
        <CodeBox raw>{snippet}</CodeBox>
        <Button className="absolute right-2 top-2" icon={Copy} onClick={copy}>
          {copied ? t('truth.copied') : t('truth.copy')}
        </Button>
      </div>
      {summary.isError && (
        <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
          {errorMessage(summary.error)}
        </p>
      )}
      {s && (
        <div data-testid="ground-truth-summary">
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Stat k={t('truth.received')} v={formatNumber(s.total)} />
            <Stat k={t('truth.lastReceived')} v={s.last_received_at ? formatDateTime(s.last_received_at) : t('truth.never')} />
            <Stat k={t('truth.loggedCalls')} v={formatNumber(s.logged_calls)} />
          </dl>
          {s.recent_windows.length > 0 && (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[22rem] text-left text-[12.5px]">
                <caption className="mb-1 text-left text-[12px] font-medium text-ink-600 dark:text-ink-300">{t('truth.coverageTitle')}</caption>
                <thead className="text-ink-500 dark:text-ink-400">
                  <tr>
                    <th className="py-1 pr-3 font-medium">{t('truth.window')}</th>
                    <th className="py-1 pr-3 text-right font-medium">{t('truth.rows')}</th>
                    <th className="py-1 pr-3 text-right font-medium">{t('truth.answered')}</th>
                    <th className="py-1 text-right font-medium">{t('metrics.label_coverage')}</th>
                  </tr>
                </thead>
                <tbody>
                  {s.recent_windows.map((w) => (
                    <tr key={w.window_start} className="border-t border-[#f1f1f3] dark:border-ink-800">
                      <td className="py-1 pr-3">{formatDate(w.window_start)}</td>
                      <td className="py-1 pr-3 text-right font-mono tabular-nums">{formatNumber(w.n_rows)}</td>
                      <td className="py-1 pr-3 text-right font-mono tabular-nums">{formatNumber(w.n_labelled)}</td>
                      <td className="py-1 text-right font-mono tabular-nums">
                        {typeof w.label_coverage === 'number' ? formatPercent(w.label_coverage, 0) : '-'}
                        {w.perf_status === 'provisional' && <span className="ml-1.5 pill-neutral">{t('perfStatus.provisional')}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Stat({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-xl border border-[#ececef] px-3 py-2 dark:border-ink-800">
      <dt className="text-[11.5px] font-medium text-ink-500">{k}</dt>
      <dd className="mt-0.5 font-mono text-[15px] tabular-nums text-ink-900 dark:text-ink-50">{v}</dd>
    </div>
  );
}
