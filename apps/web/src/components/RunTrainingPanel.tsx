/**
 * Training of one run: what went wrong, live progress, how it was trained, the
 * event log and the frozen request. On the run page and in the pipeline.
 */
import { FileText } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { FailureDebuggerCard } from '@/components/FailureDebuggerCard';
import { RunReproCard } from '@/components/RunReproCard';
import { RunRunningCard } from '@/components/RunRunningCard';
import { TrainingChart } from '@/components/TrainingChart';
import { TrainingSetupCard } from '@/components/TrainingSetupCard';
import { WorkerLoadCard } from '@/components/WorkerLoadCard';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { useRunLinks } from '@/nav/runLinks';
import { isRunPending, type RunResultsData } from '@/pages/useRunResults';

export function RunTrainingPanel({
  data,
  runId,
  status,
  error,
  startedAt,
  snapshot,
  onOpenEvents,
}: {
  data: RunResultsData;
  runId: string;
  status: string;
  error: string | null;
  startedAt: string;
  snapshot: Record<string, unknown>;
  onOpenEvents: () => void;
}) {
  const { t } = useTranslation('runs');
  const links = useRunLinks();
  const pending = isRunPending(status);
  const entries = Object.entries(snapshot);
  return (
    <div className="space-y-5">
      {error && (
        <pre className="card text-xs whitespace-pre-wrap break-words text-danger-600 dark:text-danger-500">
          {error}
        </pre>
      )}
      {status === 'failed' && <FailureDebuggerCard runId={runId} />}

      {/* While pending: animated progress card. */}
      {pending && (
        <RunRunningCard runId={runId} status={status as 'queued' | 'running'} startedAt={startedAt} />
      )}

      <TrainingSetupCard data={data} />
      <RunReproCard runId={runId} terminal={!pending} />

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2 className="inline-flex items-center gap-2 text-sm font-semibold text-ink-900 dark:text-ink-50">
              {t('runPage.eventLog')}
              <HelpTip id="runs.runLog" />
              {pending && (
                <span className="inline-flex h-1.5 w-1.5 rounded-full bg-accent-500 animate-pulse motion-reduce:animate-none" />
              )}
            </h2>
            <p className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">{t('eventLog.subtitle')}</p>
          </div>
          <Button icon={FileText} onClick={onOpenEvents}>
            {t('runPage.openEventLog')}
          </Button>
        </div>
      </Card>

      {/* Live worker load — per-trial status grid + ETA, also a timing summary afterwards. */}
      <WorkerLoadCard runId={runId} runIsTerminal={!pending} />

      {/* Live training chart — per-trial primary metric as ``model.created`` events land. */}
      <TrainingChart runId={runId} />

      {/* Request snapshot — exactly what was submitted, for reproducibility. */}
      <details open={!links.embedded}>
        <summary className="h-section cursor-pointer select-none">{t('runDetail.tabs.request')}</summary>
        <p className="text-xs text-ink-500 dark:text-ink-400 mb-3">{t('runDetail.snapshotHint')}</p>
        {entries.length === 0 ? (
          <p className="text-sm text-ink-500 dark:text-ink-400">{t('runDetail.snapshotEmpty')}</p>
        ) : (
          <dl className="card divide-y divide-ink-100 dark:divide-ink-800 p-0">
            {entries.map(([k, v]) => (
              <div key={k} className="grid grid-cols-3 gap-4 px-4 py-2.5 text-sm">
                <dt className="text-ink-500 dark:text-ink-400 font-mono text-xs col-span-1 truncate">{k}</dt>
                <dd className="text-ink-900 dark:text-ink-50 font-mono text-xs col-span-2 break-all">
                  {v == null ? (
                    <span className="text-ink-500 dark:text-ink-400">—</span>
                  ) : typeof v === 'object' ? (
                    JSON.stringify(v)
                  ) : (
                    String(v)
                  )}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </details>
    </div>
  );
}
