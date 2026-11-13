/** Pure helpers for the batch-predict panel (kept out of the component for tests). */

import { errorMessage } from '@/api/client';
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

/** Plain-language status for a non-expert. */
export const STATUS_LABEL: Record<BatchJobStatus, string> = {
  queued: 'Waiting to start',
  running: 'Predicting',
  succeeded: 'Done',
  failed: 'Failed',
};

export function formatBytes(n: number | null | undefined): string {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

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
export function uploadErrorMessage(err: unknown): string {
  const status = (err as { response?: { status?: number } } | null)?.response?.status;
  const detail = errorMessage(err);
  switch (status) {
    case 413: {
      const cap = /(\d+)\s*MB/i.exec(detail)?.[1];
      return cap
        ? `The file is too large. The upload limit is ${cap} MB.`
        : 'The file is too large to upload.';
    }
    case 415:
      return 'This file type is not supported. Upload a .csv, .xlsx (Excel) or .parquet file.';
    case 400:
      return /empty/i.test(detail) ? 'The file is empty.' : `The file was not accepted: ${detail}`;
    case 409:
      return 'This deployment is not active, so it cannot run predictions.';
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
export function describeJobError(job: BatchJob): JobErrorText {
  const raw = job.error?.trim() ?? '';
  if (!raw) return { summary: 'The batch prediction failed. No error message was recorded.', detail: null };
  const lower = raw.toLowerCase();
  if (lower.startsWith('could not parse')) {
    return {
      summary:
        'The file could not be read. Check that it opens in a spreadsheet tool and that it is really a CSV, Excel (.xlsx) or Parquet file.',
      detail: raw,
    };
  }
  if (lower.includes('has no rows')) {
    return { summary: 'The file has column headers but no rows to predict.', detail: null };
  }
  if (lower.startsWith('prediction failed')) {
    return {
      summary:
        'The model could not predict on this file. Often a column holds the wrong kind of value (for example text where a number is expected).',
      detail: raw,
    };
  }
  if (lower.includes('no resolvable model') || lower.includes('no longer exists')) {
    return { summary: 'The model behind this deployment is no longer available.', detail: raw };
  }
  return { summary: 'The batch prediction failed.', detail: raw };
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
