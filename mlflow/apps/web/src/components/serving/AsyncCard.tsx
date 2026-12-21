/** Answers delivered later: how to send a request, and the latest ones with their state. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Hourglass } from 'lucide-react';
import { asyncPredictionsApi, deploymentsApi } from '@/api/endpoints';
import { localizeCode } from '@/api/errors';
import { CopyField } from '@/components/deploy/CopyField';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { HINT, TD, TH, asyncCurl, asyncTone } from './servingUi';

export function AsyncCard({ deploymentId, slug }: { deploymentId: string; slug: string }) {
  const { t } = useTranslation('deploy');
  const endpoint = useQuery({
    queryKey: ['deployments', deploymentId, 'endpoint'],
    queryFn: () => deploymentsApi.endpoint(deploymentId),
  });
  const list = useQuery({
    queryKey: ['async-predictions', deploymentId],
    queryFn: () => asyncPredictionsApi.list(deploymentId),
    refetchInterval: (q) => (q.state.status === 'error' ? false : 15_000),
  });
  const predictUrl =
    endpoint.data?.url ?? `${window.location.origin}/api/v1/deployments/${slug}/predict`;
  const asyncUrl = predictUrl.replace(/\/predict$/, '/predict-async');
  const example = endpoint.data?.example_request;
  const rows = example && 'rows' in example ? example.rows : [{}];
  const items = list.data?.items ?? [];
  // The stored message is the exception text: explain by code.
  const failure = (code: string | null) => {
    if (code === 'deployment_not_serving') return t('serving.async.notServing');
    const known = code === 'prediction_failed' ? null : localizeCode(code, null, null);
    return known ?? t('serving.async.failed');
  };

  return (
    <Card
      header={
        <>
          <Hourglass className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.asyncInference">{t('serving.async.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3">
        <p className={HINT}>
          <WithHelp id="deploy.asyncCallback">{t('serving.async.hint')}</WithHelp>
        </p>
        <CopyField label={t('serving.async.example')} value={asyncCurl(asyncUrl, rows)} multiline />
        <p className={HINT}>{t('serving.async.pollHint')}</p>
        {list.isError ? (
          <p className={HINT}>{t('serving.async.loadError')}</p>
        ) : items.length === 0 ? (
          <p className={HINT}>{t('serving.async.empty')}</p>
        ) : (
          <div className="-mx-3.5 overflow-x-auto px-3.5">
            <table className="w-full min-w-[32rem] text-sm" aria-label={t('serving.async.recent')}>
              <thead>
                <tr>
                  <th className={TH}>{t('serving.async.colCreated')}</th>
                  <th className={TH}>{t('serving.async.colStatus')}</th>
                  <th className={TH}>{t('serving.async.colRows')}</th>
                  <th className={TH}>{t('serving.async.colCallback')}</th>
                </tr>
              </thead>
              <tbody>
                {items.slice(0, 20).map((a) => (
                  <tr key={a.id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                    <td className={`${TD} whitespace-nowrap`}>{formatDateTime(a.created_at)}</td>
                    <td className={TD}>
                      <StatusChip tone={asyncTone[a.status]}>{t(`serving.asyncStatus.${a.status}`)}</StatusChip>
                      {a.error && <div className="mt-1 text-[11.5px] text-danger-700 dark:text-danger-500">{failure(a.error.code)}</div>}
                    </td>
                    <td className={`${TD} font-mono tabular-nums`}>{formatInteger(a.n_rows)}</td>
                    <td className={TD}>
                      {a.callback_url
                        ? t(`serving.async.callback.${a.callback_status ?? 'pending'}`)
                        : t('serving.async.callback.none')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Card>
  );
}
