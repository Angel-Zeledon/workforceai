/** Downloads in progress, at the bottom right of the shell (all pages). */
import { AlertTriangle, CheckCircle2, Loader2, RotateCcw, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { formatBytes } from '@/pages/runResults.helpers';
import { useDownloads, type DownloadItem } from '@/state/downloads';

function Row({ item }: { item: DownloadItem }) {
  const { t } = useTranslation('runs');
  const start = useDownloads((s) => s.start);
  const cancel = useDownloads((s) => s.cancel);
  const dismiss = useDownloads((s) => s.dismiss);
  const running = item.status === 'running';
  const failed = item.status === 'error';
  // The total of a zip made on the fly is an estimate: never show more than 99%.
  const percent =
    running && item.total ? Math.min(99, Math.floor((item.loaded / item.total) * 100)) : null;
  const Icon = running ? Loader2 : failed ? AlertTriangle : CheckCircle2;
  return (
    <li className="px-3.5 py-2.5">
      <div className="flex items-start gap-2.5">
        <Icon
          aria-hidden
          className={`mt-0.5 h-4 w-4 shrink-0 ${
            failed
              ? 'text-danger-600'
              : running
                ? 'animate-spin text-accent-600 motion-reduce:animate-none'
                : 'text-success-600'
          }`}
        />
        <div className="min-w-0 flex-1 text-[13px]">
          <p className="truncate font-medium text-ink-900 dark:text-ink-50" title={item.filename}>
            {item.label}
          </p>
          <p className="break-words text-[12px] text-ink-500 dark:text-ink-400">
            {failed
              ? t('downloads.failed', { error: errorMessage(item.error) })
              : running
                ? item.loaded === 0
                  ? t('downloads.preparing')
                  : percent !== null
                    ? t('downloads.progress', { percent, size: formatBytes(item.loaded) })
                    : t('downloads.received', { size: formatBytes(item.loaded) })
                : t('downloads.done', { size: formatBytes(item.loaded) })}
          </p>
          {running && (
            <div
              role="progressbar"
              aria-label={t('downloads.progressAria', { name: item.label })}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={percent ?? undefined}
              className="mt-1.5 h-1 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
            >
              <div
                className={`h-full rounded-full bg-accent-600 ${percent === null ? 'w-1/3 animate-pulse motion-reduce:animate-none' : ''}`}
                style={percent === null ? undefined : { width: `${percent}%` }}
              />
            </div>
          )}
        </div>
        {failed && item.errorStatus !== 422 && (
          <button
            type="button"
            onClick={() => void start(item)}
            aria-label={t('downloads.retry', { name: item.label })}
            title={t('downloads.retry', { name: item.label })}
            className="rounded-md p-1 text-ink-500 hover:bg-ink-100 hover:text-ink-900 dark:hover:bg-ink-800 dark:hover:text-ink-50"
          >
            <RotateCcw aria-hidden className="h-4 w-4" />
          </button>
        )}
        <button
          type="button"
          onClick={() => (running ? cancel(item.key) : dismiss(item.key))}
          aria-label={t(running ? 'downloads.cancel' : 'downloads.dismiss', { name: item.label })}
          title={t(running ? 'downloads.cancel' : 'downloads.dismiss', { name: item.label })}
          className="rounded-md p-1 text-ink-500 hover:bg-ink-100 hover:text-ink-900 dark:hover:bg-ink-800 dark:hover:text-ink-50"
        >
          <X aria-hidden className="h-4 w-4" />
        </button>
      </div>
    </li>
  );
}

export function DownloadTray() {
  const { t } = useTranslation('runs');
  const items = useDownloads((s) => s.items);
  if (items.length === 0) return null;
  return (
    <section
      aria-label={t('downloads.trayAria')}
      data-testid="download-tray"
      className="fixed inset-x-4 bottom-[84px] z-40 max-h-[50vh] overflow-y-auto rounded-[12px] border border-[#ececef] bg-white shadow-[0_8px_24px_rgba(9,9,11,0.16)] dark:border-ink-700 dark:bg-ink-900 sm:left-auto sm:w-[340px] md:bottom-6 md:right-6"
    >
      <ul aria-live="polite" className="divide-y divide-[#ececef] dark:divide-ink-800">
        {items.map((i) => (
          <Row key={i.key} item={i} />
        ))}
      </ul>
    </section>
  );
}
