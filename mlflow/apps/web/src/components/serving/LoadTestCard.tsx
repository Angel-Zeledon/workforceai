/** Send a burst of example requests through the real serving path and report the latency spread. */
import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Gauge } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { servingApi } from '@/api/endpoints';
import type { LoadTestReport } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { HINT, LABEL, NUM_INPUT, fmtMs, numOrNull } from './servingUi';

export interface LoadTestCardProps {
  deploymentId: string;
  last: LoadTestReport | null;
  canWrite: boolean;
  onDone: () => void;
}

export function LoadTestCard({ deploymentId, last, canWrite, onDone }: LoadTestCardProps) {
  const { t } = useTranslation('deploy');
  const [requests, setRequests] = useState('100');
  const [concurrency, setConcurrency] = useState('4');
  const run = useMutation({
    mutationFn: () =>
      servingApi.loadTest(deploymentId, {
        requests: Math.round(numOrNull(requests) as number),
        concurrency: Math.round(numOrNull(concurrency) as number),
      }),
    onSuccess: onDone,
  });
  const n = numOrNull(requests);
  const c = numOrNull(concurrency);
  const valid = n != null && n >= 1 && c != null && c >= 1;
  const report = run.data ?? last;

  return (
    <Card
      header={
        <>
          <Gauge className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.loadTest">{t('serving.loadTest.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3">
        <p className={HINT}>{t('serving.loadTest.hint')}</p>
        {canWrite && (
          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <div className="flex items-center gap-1">
                <label htmlFor="lt-requests" className={LABEL}>
                {t('serving.loadTest.requests')}
              </label>
                <HelpTip id="deploy.loadTest" />
              </div>
              <input
                id="lt-requests"
                type="number"
                min={1}
                className={NUM_INPUT}
                value={requests}
                onChange={(e) => setRequests(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <div className="flex items-center gap-1">
                <label htmlFor="lt-concurrency" className={LABEL}>
                {t('serving.loadTest.concurrency')}
              </label>
                <HelpTip id="deploy.loadTest" />
              </div>
              <input
                id="lt-concurrency"
                type="number"
                min={1}
                className={NUM_INPUT}
                value={concurrency}
                onChange={(e) => setConcurrency(e.target.value)}
              />
            </div>
            <Button variant="primary" disabled={!valid || run.isPending} onClick={() => run.mutate()}>
              {run.isPending ? t('serving.loadTest.running') : t('serving.loadTest.run')}
            </Button>
          </div>
        )}
        {run.error && (
          <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
            {errorMessage(run.error)}
          </p>
        )}
        {report ? <Report report={report} /> : <p className={HINT}>{t('serving.loadTest.none')}</p>}
      </div>
    </Card>
  );
}

function Report({ report: r }: { report: LoadTestReport }) {
  const { t } = useTranslation('deploy');
  const cells: [string, string][] = [
    [t('serving.loadTest.p50'), fmtMs(r.latency_ms.p50)],
    [t('serving.loadTest.p95'), fmtMs(r.latency_ms.p95)],
    [t('serving.loadTest.p99'), fmtMs(r.latency_ms.p99)],
    [t('serving.loadTest.mean'), fmtMs(r.latency_ms.mean)],
    [t('serving.loadTest.max'), fmtMs(r.latency_ms.max)],
    [t('serving.loadTest.rps'), r.rps.toFixed(1)],
  ];
  return (
    <section aria-label={t('serving.loadTest.result')} className="space-y-2">
      <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
        {t('serving.loadTest.summary', {
          ok: formatInteger(r.ok),
          requests: formatInteger(r.requests),
          errors: formatInteger(r.errors),
          concurrency: r.concurrency,
          seconds: (r.duration_ms / 1000).toFixed(1),
          backend: t(`serving.backend.${r.backend}`),
          date: formatDateTime(r.at),
        })}
      </p>
      <dl className="grid grid-cols-3 gap-2 sm:grid-cols-6">
        {cells.map(([k, v]) => (
          <div key={k} className="rounded-lg border border-[#ececef] px-2.5 py-2 dark:border-ink-800">
            <dt className="text-[11.5px] text-ink-500">{k}</dt>
            <dd className="mt-0.5 font-mono text-[14px] tabular-nums text-ink-900 dark:text-ink-50">{v}</dd>
          </div>
        ))}
      </dl>
      {r.error_samples.length > 0 && (
        <ul className="space-y-0.5 text-[12px] text-danger-700 dark:text-danger-500" aria-label={t('serving.loadTest.errorSamples')}>
          {r.error_samples.map((e, i) => (
            <li key={i} className="break-words font-mono">
              {e}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
