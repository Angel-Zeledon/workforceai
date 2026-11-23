/**
 * Live "run is in flight" card — fed by the engine event stream.
 *
 * The engine emits per-model `model.compared` events while
 * `compare_models` runs. We poll `/runs/:id/events?tail=true` every
 * 1.5s and use those events to render:
 *
 *   - A stage line (latest event with friendly text).
 *   - A real progress bar (succeeded / total candidates) when compare is
 *     in flight, plus an ETA based on the average per-model duration.
 *   - A live mini-leaderboard of the models trained so far, ranked by
 *     the run's primary sort metric so the user sees the leader emerge.
 *
 * No more skeleton-strip placeholder — actual data lands as soon as the
 * first model finishes.
 */

import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import type { RunEvent } from '@/api/types';
import { useModelNames } from '@/hooks/useModelNames';
import { eventMessage } from './eventMessage';
import { EMPTY_VALUE, formatDuration, formatInteger } from '@/i18n/format';

const STATUS_PHRASE = {
  queued: 'runningCard.status.queued',
  running: 'runningCard.status.running',
} as const;

const KIND_PHRASE = {
  'experiment.started': 'runningCard.kind.experimentStarted',
  'experiment.fitted': 'runningCard.kind.experimentFitted',
  'model.compare.started': 'runningCard.kind.compareStarted',
  'model.create.started': 'runningCard.kind.createStarted',
  'model.tune.started': 'runningCard.kind.tuneStarted',
  'model.tuned': 'runningCard.kind.tuned',
  'model.compare.finished': 'runningCard.kind.compareFinished',
  'model.predicted': 'runningCard.kind.predicted',
} as const;
type KindKey = (typeof KIND_PHRASE)[keyof typeof KIND_PHRASE];

function fmtElapsed(start: string | null | undefined): string {
  if (!start) return EMPTY_VALUE;
  // Some servers emit ISO without a timezone suffix; JS then parses it as
  // local time and the diff comes out negative when the user is east of
  // UTC. Treat ambiguous values as UTC by appending Z when no offset is
  // present (timezone-aware ISO already has +/- or Z and is left alone).
  const normalised = /[zZ]|[+-]\d{2}:?\d{2}$/.test(start) ? start : `${start}Z`;
  const ms = Date.now() - Date.parse(normalised);
  if (!Number.isFinite(ms) || ms < 0) return EMPTY_VALUE;
  // Whole seconds, so the ticking counter does not show fractions.
  return formatDuration(ms < 1000 ? ms : Math.floor(ms / 1000) * 1000);
}

interface CompareProgress {
  total: number;
  succeededCount: number;
  failedCount: number;
  /** Avg ms per succeeded model — drives the ETA. */
  avgDurationMs: number | null;
}

/** Walk the event tail and pull out enough to render the progress bar + ETA. */
function deriveProgress(events: RunEvent[] | undefined): CompareProgress | null {
  if (!events || events.length === 0) return null;
  let total = 0;
  let succeeded = 0;
  let failed = 0;
  let durationSum = 0;

  for (const e of events) {
    if (e.kind === 'model.compare.started') {
      const p = (e.payload ?? {}) as { n_candidates?: number };
      if (typeof p.n_candidates === 'number') total = p.n_candidates;
    } else if (e.kind === 'model.compared') {
      const p = (e.payload ?? {}) as { status?: string };
      if (p.status === 'failed') {
        failed += 1;
      } else {
        succeeded += 1;
        if (typeof e.duration_ms === 'number') durationSum += e.duration_ms;
      }
    }
  }
  if (total === 0 && succeeded === 0 && failed === 0) return null;
  return {
    total,
    succeededCount: succeeded,
    failedCount: failed,
    avgDurationMs: succeeded > 0 ? durationSum / succeeded : null,
  };
}

export interface RunRunningCardProps {
  runId: string;
  status: 'queued' | 'running';
  startedAt: string | null | undefined;
}

export function RunRunningCard({ runId, status, startedAt }: RunRunningCardProps) {
  const { t } = useTranslation('runs');
  // Re-render each second so the elapsed counter ticks.
  const [, force] = useState(0);
  useEffect(() => {
    const id = setInterval(() => force((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, []);

  const events = useQuery({
    queryKey: ['runs', runId, 'events', 'tail'],
    queryFn: () => runsApi.events(runId, { limit: 200, tail: true }),
    refetchInterval: 1500,
  });

  const names = useModelNames();
  const lastEvent = events.data?.[events.data.length - 1];
  // Localized sentence from the event's kind + payload; the engine's English
  // message is shown only for kinds this build does not know.
  const detail = lastEvent
    ? (eventMessage(t, lastEvent, (id) => names.resolve(id) ?? id) ?? lastEvent.message ?? null)
    : null;
  const kindKey = lastEvent
    ? (KIND_PHRASE as Record<string, KindKey | undefined>)[lastEvent.kind]
    : undefined;
  const stage = lastEvent
    ? kindKey
      ? t(kindKey)
      : (lastEvent.message ?? lastEvent.kind)
    : t(STATUS_PHRASE[status]);

  const progress = useMemo(() => deriveProgress(events.data), [events.data]);
  const completed =
    (progress?.succeededCount ?? 0) + (progress?.failedCount ?? 0);
  const total = progress?.total ?? 0;
  const pct = total > 0 ? Math.min(100, (completed / total) * 100) : 0;
  const eta =
    progress && total > 0 && completed > 0 && completed < total && progress.avgDurationMs
      ? progress.avgDurationMs * (total - completed)
      : null;

  return (
    <section>
      <div className="card relative overflow-hidden">
        {/* Subtle animated stripe behind the content */}
        <div className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-transparent via-accent-500 to-transparent animate-pulse motion-reduce:animate-none" />

        <div className="flex items-start gap-4">
          <span className="relative shrink-0 mt-1">
            <span className="block h-2.5 w-2.5 rounded-full bg-accent-500 animate-ping motion-reduce:animate-none absolute inset-0" />
            <span className="block h-2.5 w-2.5 rounded-full bg-accent-500" />
          </span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium text-ink-900 dark:text-ink-50">
              {stage}
            </p>
            {detail && detail !== stage && (
              <p className="mt-1 text-xs text-ink-500 dark:text-ink-400 truncate">{detail}</p>
            )}
          </div>
          <div className="text-right shrink-0">
            <p className="text-[11px] uppercase tracking-wider text-ink-500 dark:text-ink-400 font-medium">
              {t('runningCard.elapsed')}
            </p>
            <p className="text-sm font-mono tabular-nums text-ink-700 dark:text-ink-300">
              {fmtElapsed(startedAt)}
            </p>
          </div>
        </div>

        {/* Progress + ETA — shown once compare has started. */}
        {progress && total > 0 && (
          <div className="mt-5">
            <div className="flex items-baseline justify-between text-xs text-ink-500 dark:text-ink-400 mb-1.5">
              <span>
                <Trans
                  t={t}
                  i18nKey="runningCard.trained"
                  values={{ done: formatInteger(completed), total: formatInteger(total) }}
                  components={{
                    b: (
                      <span className="text-ink-900 dark:text-ink-50 font-medium tabular-nums" />
                    ),
                  }}
                />
                {progress.failedCount > 0 && (
                  <span className="ml-2 text-danger-700 dark:text-danger-400">
                    {t('runningCard.failed', {
                      count: progress.failedCount,
                      n: formatInteger(progress.failedCount),
                    })}
                  </span>
                )}
              </span>
              {eta !== null && (
                <span className="tabular-nums">
                  {t('runningCard.remaining', { duration: formatDuration(eta) })}
                </span>
              )}
            </div>
            <div className="h-2 rounded-full bg-ink-100 dark:bg-ink-800 overflow-hidden">
              <div
                className="h-full bg-accent-500 transition-all duration-500"
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>
        )}

        {/* Pre-compare placeholder — keeps the card from collapsing while
            the first events are still flowing. Once the progress bar above
            takes over there's no need for skeletons. */}
        {!progress && (
          <div className="mt-5 space-y-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <div
                key={i}
                className="h-4 rounded bg-ink-100 dark:bg-ink-800 animate-pulse motion-reduce:animate-none"
                style={{ animationDelay: `${i * 100}ms`, opacity: 1 - i * 0.15 }}
              />
            ))}
          </div>
        )}

        <p className="mt-4 text-xs text-ink-500 dark:text-ink-400">
          {t('runningCard.footer')}
        </p>
      </div>
    </section>
  );
}
