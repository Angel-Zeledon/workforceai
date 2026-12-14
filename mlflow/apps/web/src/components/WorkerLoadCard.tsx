/**
 * Live worker-load card for a parallel Run.
 *
 * Phase 0-v2: a ``compare`` Run owns N Trials, each picked up
 * independently by a worker. This card polls ``/runs/:id/trials`` and
 * renders:
 *
 *   - A concurrency gauge — "X of Y trials running in parallel"
 *   - A per-Trial status grid — every algorithm with its own pill
 *   - A completion bar — succeeded / total
 *   - An ETA — projected finish time from completed-trial durations
 *
 * Poll cadence is 1500ms while ANY trial is still queued/running,
 * stops once everything is terminal.
 */

import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { EMPTY_VALUE, formatDuration, formatFixed, formatInteger, formatPercent } from '@/i18n/format';

type TrialStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

interface TrialLite {
  id: string;
  model_id: string;
  status: TrialStatus;
  duration_ms: number | null;
  rank: number | null;
  metrics: Record<string, number>;
  error: string | null;
}

export interface WorkerLoadCardProps {
  runId: string;
  /** Whether the parent Run has already reached a terminal state. A Run
   *  that fails before it ever writes a Trial row leaves this card with
   *  an empty list forever — without this flag the "no trials yet, keep
   *  polling" branch below would never stop. Optional so existing
   *  callers keep their old behaviour. */
  runIsTerminal?: boolean;
}

const STATUS_DOT: Record<TrialStatus, string> = {
  queued: 'bg-ink-300 dark:bg-ink-700',
  running:
    'bg-accent-500 ring-2 ring-accent-200 dark:ring-accent-500/20 animate-pulse',
  succeeded: 'bg-success-500',
  failed: 'bg-danger-500',
  cancelled: 'bg-amber-400',
};

/** Labels for the statuses that reach the chip's fallback branch. */
const TERMINAL_STATUS = {
  queued: 'workerLoad.status.waiting',
  running: 'workerLoad.status.training',
  succeeded: 'workerLoad.status.succeeded',
  failed: 'workerLoad.status.failed',
  cancelled: 'workerLoad.status.cancelled',
} as const satisfies Record<TrialStatus, string>;

const STATUS_TEXT: Record<TrialStatus, string> = {
  queued: 'text-ink-500',
  running: 'text-accent-700 dark:text-accent-300 font-medium',
  succeeded: 'text-success-700 dark:text-success-400',
  failed: 'text-danger-700 dark:text-danger-400',
  cancelled: 'text-amber-700 dark:text-amber-400',
};

function fmtMs(ms: number | null | undefined): string {
  return ms ? formatDuration(ms) : EMPTY_VALUE;
}

export function WorkerLoadCard({ runId, runIsTerminal }: WorkerLoadCardProps) {
  const { t } = useTranslation('admin');
  // Poll while anything's still in flight; stop polling once all
  // trials are terminal (saves bandwidth + DB hits).
  const trials = useQuery({
    queryKey: ['runs', runId, 'trials', 'worker-load'],
    queryFn: () => runsApi.trials(runId),
    refetchInterval: (q) => {
      const items = (q.state.data?.items ?? []) as TrialLite[];
      // No trials yet: keep waiting for the first one to be scheduled —
      // unless the Run itself is already finished, in which case none is
      // ever coming and polling here would never stop.
      if (items.length === 0) return runIsTerminal ? false : 1500;
      const stillRunning = items.some(
        (t) => t.status === 'queued' || t.status === 'running',
      );
      return stillRunning ? 1500 : false;
    },
  });

  const stats = useMemo(() => {
    const items = (trials.data?.items ?? []) as TrialLite[];
    const total = items.length;
    const running = items.filter((t) => t.status === 'running').length;
    const succeeded = items.filter((t) => t.status === 'succeeded').length;
    const failed = items.filter((t) => t.status === 'failed').length;
    const queued = items.filter((t) => t.status === 'queued').length;
    const completed = succeeded + failed;
    const completedDurations = items
      .filter((t) => t.duration_ms != null && t.status === 'succeeded')
      .map((t) => t.duration_ms as number);
    const avgMs =
      completedDurations.length > 0
        ? completedDurations.reduce((a, b) => a + b, 0) /
          completedDurations.length
        : null;
    // Naive ETA: assume the remaining queued+running trials each take
    // about ``avgMs``, divided by current concurrency (or 1 if nothing
    // is running yet).
    const concurrency = Math.max(running, 1);
    const remaining = queued + running;
    const etaMs =
      avgMs && remaining > 0 ? (avgMs * remaining) / concurrency : null;
    return {
      total,
      running,
      succeeded,
      failed,
      queued,
      completed,
      avgMs,
      etaMs,
      pctComplete: total > 0 ? (completed / total) * 100 : 0,
    };
  }, [trials.data]);

  if (trials.isLoading) {
    return <div className="card text-sm text-ink-500">{t('workerLoad.loading')}</div>;
  }

  const items = (trials.data?.items ?? []) as TrialLite[];
  if (items.length === 0) return null;

  const allTerminal = stats.queued === 0 && stats.running === 0;
  const failedTrials = items.filter((t) => t.status === 'failed');

  return (
    <section className="card space-y-4">
      <header className="flex items-baseline justify-between gap-4">
        <div>
          <h3 className="h-section">
            {allTerminal ? t('workerLoad.summaryTitle') : t('workerLoad.workersTitle')}
          </h3>
          <p className="muted small mt-1">
            {allTerminal
              ? stats.failed
                ? t('workerLoad.finishedWithFailures', {
                    succeeded: formatInteger(stats.succeeded),
                    failed: formatInteger(stats.failed),
                  })
                : t('workerLoad.finished', { succeeded: formatInteger(stats.succeeded) })
              : t('workerLoad.progress', {
                  running: formatInteger(stats.running),
                  queued: formatInteger(stats.queued),
                  completed: formatInteger(stats.completed),
                  total: formatInteger(stats.total),
                })}
          </p>
        </div>
        {!allTerminal && stats.etaMs != null && (
          <div className="text-right">
            <p className="muted small">{t('workerLoad.eta')}</p>
            <p className="text-sm font-medium tabular-nums">
              {t('workerLoad.etaRemaining', { duration: fmtMs(stats.etaMs) })}
            </p>
          </div>
        )}
      </header>

      {/* Progress bar */}
      <div>
        <div className="flex justify-between text-xs muted mb-1">
          <span>
            {t('workerLoad.percentComplete', { percent: formatPercent(stats.pctComplete / 100, 0) })}
          </span>
          <span>
            <Trans
              t={t}
              i18nKey="workerLoad.avgPerTrial"
              values={{ duration: fmtMs(stats.avgMs) }}
              components={{ num: <span className="tabular-nums" /> }}
            />
          </span>
        </div>
        <div className="h-2 w-full rounded-full bg-ink-100 dark:bg-ink-800 overflow-hidden">
          <div
            className="h-full bg-accent-500 transition-all duration-500"
            style={{ width: `${stats.pctComplete}%` }}
          />
        </div>
      </div>

      {/* Per-trial grid */}
      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
        {items.map((t) => (
          <TrialChip key={t.id} trial={t} />
        ))}
      </div>

      {/* Failures, spelled out. The chip above only has room for the word
          "failed"; a trial that died must not do so silently, so the
          engine's error text is reproduced in full here. */}
      {failedTrials.length > 0 && (
        <div className="rounded-md border border-danger-200 dark:border-danger-500/30 bg-danger-50/60 dark:bg-danger-500/5 px-3 py-2.5 space-y-1.5">
          <p className="text-xs font-medium text-danger-700 dark:text-danger-400">
            {t('workerLoad.trialsFailed', { count: failedTrials.length })}
          </p>
          <ul className="space-y-1">
            {failedTrials.map((tr) => (
              <li
                key={tr.id}
                className="text-[11px] text-danger-700 dark:text-danger-400"
              >
                <span className="font-mono font-medium">{tr.model_id}</span>
                <span className="mx-1.5 text-danger-400" aria-hidden>
                  ·
                </span>
                {tr.error ? (
                  <details className="mt-0.5">
                    <summary className="cursor-pointer">{t('workerLoad.errorDetails')}</summary>
                    <span className="mt-1 block break-words whitespace-pre-wrap font-mono">
                      {tr.error}
                    </span>
                  </details>
                ) : (
                  <span>{t('workerLoad.noErrorDetail')}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function TrialChip({ trial }: { trial: TrialLite }) {
  const { t } = useTranslation('admin');
  const primary = (() => {
    const m = trial.metrics ?? {};
    for (const k of ['Accuracy', 'AUC', 'F1', 'R2'] as const) {
      if (typeof m[k] === 'number') return { name: k, value: m[k] };
    }
    return null;
  })();

  return (
    <div className="flex items-center gap-2.5 rounded-md border border-ink-200 dark:border-ink-800 px-3 py-2">
      <span
        aria-hidden
        className={`h-2.5 w-2.5 rounded-full shrink-0 ${STATUS_DOT[trial.status]}`}
      />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium truncate">{trial.model_id}</p>
        <p className={`text-xs truncate ${STATUS_TEXT[trial.status]}`}>
          {trial.status === 'succeeded' && primary
            ? `${primary.name} ${formatFixed(primary.value, 3)}`
            : trial.status === 'running'
              ? t('workerLoad.status.training')
              : trial.status === 'queued'
                ? t('workerLoad.status.waiting')
                : trial.status === 'failed'
                  ? t('workerLoad.status.failed')
                  : t(TERMINAL_STATUS[trial.status], { defaultValue: trial.status })}
        </p>
      </div>
      {trial.status === 'succeeded' && trial.duration_ms != null && (
        <span className="text-xs muted tabular-nums shrink-0">
          {fmtMs(trial.duration_ms)}
        </span>
      )}
    </div>
  );
}
