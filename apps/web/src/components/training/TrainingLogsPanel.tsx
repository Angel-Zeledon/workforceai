/**
 * Live logs of a training job: asks `/training-jobs/{id}/logs?after=<next>`
 * every few seconds and appends the new lines until the server says `done`.
 * Monospace, one colour per stream (with a text tag, not colour alone), and
 * it keeps the newest line in view unless "Follow new lines" is turned off.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trainingJobsApi, type LogStream, type TrainingLogLine } from '@/api/training';
import { WithHelp } from '@/components/ui/HelpTip';

/** Lines kept in the page; older ones scroll out (the server keeps them all). */
export const MAX_LOG_LINES = 5000;
/** A full page means more lines are waiting: ask again at once. */
const PAGE = 500;

const STREAM_CLASS: Record<LogStream, string> = {
  stdout: 'text-ink-100',
  stderr: 'text-red-300',
  system: 'text-sky-300 italic',
};

export interface TrainingLogsPanelProps {
  jobId: string;
  /** Polling period in ms (tests pass a small one). */
  intervalMs?: number;
  /** Only the lines of this node (rank); null or absent = every node. The server keeps and sends them all. */
  node?: number | null;
}

export function TrainingLogsPanel({ jobId, intervalMs = 3000, node = null }: TrainingLogsPanelProps) {
  const { t } = useTranslation('training');
  const [lines, setLines] = useState<TrainingLogLine[]>([]);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [follow, setFollow] = useState(true);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    let after = 0;
    const tick = async () => {
      try {
        const page = await trainingJobsApi.logs(jobId, after, PAGE);
        if (cancelled) return;
        after = page.next;
        if (page.lines.length) setLines((prev) => [...prev, ...page.lines].slice(-MAX_LOG_LINES));
        setError(null);
        if (page.done) {
          setDone(true);
          return;
        }
        timer = window.setTimeout(() => void tick(), page.lines.length >= PAGE ? 0 : intervalMs);
      } catch (err) {
        if (cancelled) return;
        setError(err);
        timer = window.setTimeout(() => void tick(), intervalMs);
      }
    };
    void tick();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [jobId, intervalMs]);

  const visible = node == null ? lines : lines.filter((l) => l.node === node);
  useEffect(() => {
    const box = boxRef.current;
    if (follow && box) box.scrollTop = box.scrollHeight;
  }, [visible.length, follow]);

  return (
    <section className="card space-y-3" aria-labelledby="training-logs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="training-logs" className="flex items-center gap-2 text-sm font-semibold text-ink-900 dark:text-ink-50">
          <WithHelp id="training.logs">{t('detail.logs')}</WithHelp>
          {done ? (
            <span className="pill-neutral">{t('detail.logsDone')}</span>
          ) : (
            <span className="pill-accent">{t('detail.logsLive')}</span>
          )}
        </h2>
        <label className="flex items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} />
          {t('detail.follow')}
        </label>
      </div>
      {error ? (
        <p role="alert" className="error">
          {errorMessage(error)}
        </p>
      ) : null}
      <div
        ref={boxRef}
        role="log"
        aria-live="polite"
        aria-label={t('detail.logs')}
        tabIndex={0}
        className="max-h-[28rem] min-h-[8rem] overflow-auto rounded-lg border border-ink-200 bg-ink-950 p-3 font-mono text-xs leading-5 dark:border-ink-800"
      >
        {visible.length === 0 ? (
          <p className="text-ink-400">{node == null ? t('detail.logsEmpty') : t('detail.logsEmptyNode', { node })}</p>
        ) : (
          visible.map((l) => (
            <div key={`${l.node}-${l.seq}`} className={`whitespace-pre-wrap break-all ${STREAM_CLASS[l.stream] ?? STREAM_CLASS.stdout}`}>
              <span className="select-none text-ink-500" data-i18n-ignore>
                [{l.node}]{' '}
              </span>
              {l.stream !== 'stdout' ? (
                <span className="mr-1 select-none rounded bg-white/10 px-1 text-[10px] uppercase not-italic text-ink-300">
                  {t(`detail.streams.${l.stream}`)}
                </span>
              ) : null}
              <span data-i18n-ignore>{l.text}</span>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
