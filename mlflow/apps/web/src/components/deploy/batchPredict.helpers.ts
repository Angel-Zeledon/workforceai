/** Pure helpers for the batch-predict panel (kept out of the component for tests). */

import type { TFunction } from 'i18next';
import { errorMessage } from '@/api/client';
import { localizeCode, parseApiError } from '@/api/errors';
import type { BatchJob, BatchJobStatus } from '@/api/types';

/** Extensions the server accepts (see `FORMATS` in `batch_predictions.py`). */
export const BATCH_EXTENSIONS = ['.csv', '.xlsx', '.parquet'] as const;
export const BATCH_ACCEPT = BATCH_EXTENSIONS.join(',');

export function isSupportedBatchFile(name: string): boolean {
  const lower = name.toLowerCase();
  return BATCH_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

export function isTerminal(status: BatchJobStatus): boolean {
  return status === 'succeeded' || status === 'failed';
}

/** Plain-language status for a non-expert (catalogue keys, ns `deploy`). */
export const STATUS_LABEL = {
  queued: 'batchPredict.jobStatus.queued',
  running: 'batchPredict.jobStatus.running',
  succeeded: 'batchPredict.jobStatus.succeeded',
  failed: 'batchPredict.jobStatus.failed',
} as const satisfies Record<BatchJobStatus, string>;

export interface ColumnIssues {
  missing: string[];
  /** Extra columns that actually caused the failure (not ignored ones). */
  extra: string[];
}

/**
 * Column problems recorded on a failed job, or `null` when the failure was
 * not a schema mismatch. Extra columns only count when the job did not ask
 * the server to ignore them.
 */
export function columnIssues(job: BatchJob): ColumnIssues | null {
  const d = job.error_details;
  if (job.status !== 'failed' || !d) return null;
  const missing = d.missing_columns ?? [];
  const extra = job.options?.ignore_extra_columns ? [] : (d.extra_columns ?? []);
  if (missing.length === 0 && extra.length === 0) return null;
  return { missing, extra };
}

/** Quote a CSV header cell when it contains a delimiter, quote or newline. */
function csvCell(v: string): string {
  return /[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

/** A one-line CSV (header only) with the columns the model expects. */
export function templateCsv(columns: string[]): string {
  return `${columns.map(csvCell).join(',')}\n`;
}

/** Default name for the result file when the server did not record one. */
export function resultFilename(job: BatchJob): string {
  if (job.output_filename) return job.output_filename;
  const ext = { csv: '.csv', excel: '.xlsx', parquet: '.parquet' }[job.input_format] ?? '.csv';
  return `predictions${ext}`;
}

/**
 * Plain-language message for a failed upload (`POST /deployments/{id}/batch`).
 * Known statuses get a sentence a non-expert can act on; anything else falls
 * back to the server's own `detail`.
 */
export function uploadErrorMessage(t: TFunction<'deploy'>, err: unknown): string {
  const status = (err as { response?: { status?: number } } | null)?.response?.status;
  const detail = errorMessage(err);
  switch (status) {
    case 413: {
      const cap = /(\d+)\s*MB/i.exec(detail)?.[1];
      return cap
        ? t('batchPredict.uploadError.tooLargeCap', { cap })
        : t('batchPredict.uploadError.tooLarge');
    }
    case 415:
      return t('batchPredict.uploadError.unsupported');
    case 400:
      return parseApiError(err).code === 'uploaded_file_is_empty' || /empty/i.test(detail)
        ? t('batchPredict.uploadError.empty')
        : t('batchPredict.uploadError.rejected', { detail });
    case 409:
      return t('batchPredict.uploadError.inactive');
    default:
      return detail;
  }
}

export interface JobErrorText {
  /** One sentence for a non-expert. */
  summary: string;
  /** The server's raw message, shown under "Technical details" when it adds anything. */
  detail: string | null;
}

/** Explain a failed job that is not a column mismatch (those get their own list). */
export function describeJobError(t: TFunction<'deploy'>, job: BatchJob): JobErrorText {
  const raw = job.error?.trim() ?? '';
  // A coded failure (bad values for the model's columns) says exactly what to fix.
  const coded = localizeCode(job.error_details?.code, job.error_details?.params, null);
  if (coded) return { summary: coded, detail: raw || null };
  if (!raw) return { summary: t('batchPredict.jobError.noMessage'), detail: null };
  const lower = raw.toLowerCase();
  if (lower.startsWith('could not parse')) {
    return { summary: t('batchPredict.jobError.unreadable'), detail: raw };
  }
  if (lower.includes('has no rows')) {
    return { summary: t('batchPredict.jobError.noRows'), detail: null };
  }
  if (lower.startsWith('prediction failed')) {
    return { summary: t('batchPredict.jobError.predictFailed'), detail: raw };
  }
  if (lower.includes('no resolvable model') || lower.includes('no longer exists')) {
    return { summary: t('batchPredict.jobError.modelGone'), detail: raw };
  }
  return { summary: t('batchPredict.jobError.generic'), detail: raw };
}

// ─────────────────────────────────────────────────────────── polling

/** Consecutive failed polls after which the panel stops and asks the user to retry. */
export const MAX_POLL_FAILURES = 3;

/** Unfinished jobs older than this no longer keep the recent list polling (stuck rows). */
export const STALE_JOB_MS = 6 * 60 * 60 * 1000;

/**
 * A poll error that retrying will not fix: any 4xx except timeout (408) and
 * rate limiting (429), e.g. the job was deleted (404) or access was lost.
 */
export function isPermanentPollError(err: unknown): boolean {
  const status = (err as { response?: { status?: number } } | null)?.response?.status;
  return status != null && status >= 400 && status < 500 && status !== 408 && status !== 429;
}

/**
 * Delay before the next poll: the base interval, doubled after each
 * consecutive failure, and `false` (stop) once `MAX_POLL_FAILURES` is hit.
 */
export function nextPollDelay(failures: number, baseMs: number): number | false {
  if (failures >= MAX_POLL_FAILURES) return false;
  return baseMs * 2 ** failures;
}

/** True when some listed job is still queued/running and was created recently. */
export function hasLiveJob(jobs: BatchJob[] | undefined, now: number = Date.now()): boolean {
  return (jobs ?? []).some(
    (j) => !isTerminal(j.status) && now - new Date(j.created_at).getTime() < STALE_JOB_MS,
  );
}
