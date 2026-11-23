import { describe, expect, it } from 'vitest';
import type { BatchJob } from '@/api/types';
import { i18n } from '@/i18n';
import {
  columnIssues,
  describeJobError,
  hasLiveJob,
  isPermanentPollError,
  isSupportedBatchFile,
  MAX_POLL_FAILURES,
  nextPollDelay,
  STALE_JOB_MS,
  isTerminal,
  resultFilename,
  templateCsv,
  uploadErrorMessage,
} from './batchPredict.helpers';

// The helpers take the caller's `t`; tests run in English.
const t = i18n.getFixedT('en', 'deploy');

function job(over: Partial<BatchJob> = {}): BatchJob {
  return {
    id: 'b-1',
    workspace_id: 'w-1',
    deployment_id: 'd-1',
    job_id: 'j-1',
    status: 'failed',
    input_format: 'csv',
    input_filename: 'customers.csv',
    input_bytes: 100,
    output_filename: null,
    n_rows: null,
    options: {},
    error: null,
    error_details: null,
    warnings: [],
    started_at: null,
    finished_at: null,
    created_at: '2026-11-11T00:00:00Z',
    created_by: 'u-1',
    download_url: null,
    ...over,
  };
}

function httpError(status: number, detail: string) {
  return Object.assign(new Error(`Request failed with status code ${status}`), {
    isAxiosError: true,
    response: { status, data: { detail } },
  });
}

describe('batchPredict helpers', () => {
  it('accepts only the formats the server reads', () => {
    expect(isSupportedBatchFile('a.CSV')).toBe(true);
    expect(isSupportedBatchFile('a.xlsx')).toBe(true);
    expect(isSupportedBatchFile('a.parquet')).toBe(true);
    expect(isSupportedBatchFile('a.xls')).toBe(false);
    expect(isSupportedBatchFile('a.json')).toBe(false);
  });

  it('knows the terminal statuses', () => {
    expect(isTerminal('succeeded')).toBe(true);
    expect(isTerminal('failed')).toBe(true);
    expect(isTerminal('queued')).toBe(false);
    expect(isTerminal('running')).toBe(false);
  });

  it('reads missing and extra columns from a failed job', () => {
    const j = job({
      error_details: { missing_columns: ['age'], extra_columns: ['notes'], expected_columns: ['age'] },
    });
    expect(columnIssues(j)).toEqual({ missing: ['age'], extra: ['notes'] });
  });

  it('drops extra columns the job was told to ignore', () => {
    const j = job({
      options: { ignore_extra_columns: true },
      error_details: { missing_columns: ['age'], extra_columns: ['notes'] },
    });
    expect(columnIssues(j)).toEqual({ missing: ['age'], extra: [] });
  });

  it('returns null when the failure is not a column mismatch', () => {
    expect(columnIssues(job({ error: 'boom' }))).toBeNull();
    expect(columnIssues(job({ status: 'succeeded', error_details: { missing_columns: ['a'] } }))).toBeNull();
  });

  it('builds a quoted header-only template CSV', () => {
    expect(templateCsv(['a', 'b,c', 'say "hi"'])).toBe('a,"b,c","say ""hi"""\n');
  });

  it('names the result file', () => {
    expect(resultFilename(job({ output_filename: 'x_predictions.csv' }))).toBe('x_predictions.csv');
    expect(resultFilename(job({ input_format: 'excel' }))).toBe('predictions.xlsx');
    expect(resultFilename(job({ input_format: 'parquet' }))).toBe('predictions.parquet');
  });

  it('turns upload errors into plain language', () => {
    expect(uploadErrorMessage(t, httpError(413, 'upload exceeds 64 MB cap'))).toBe(
      'The file is too large. The upload limit is 64 MB.',
    );
    expect(uploadErrorMessage(t, httpError(415, 'unsupported file type'))).toMatch(/not supported/);
    expect(uploadErrorMessage(t, httpError(400, 'uploaded file is empty'))).toBe('The file is empty.');
    expect(uploadErrorMessage(t, httpError(409, "deployment status is 'paused'; cannot serve"))).toMatch(
      /not active/,
    );
    expect(uploadErrorMessage(t, httpError(500, 'kaboom'))).toMatch(/unexpected error/i);
  });

  it('explains non-column job failures', () => {
    expect(describeJobError(t, job({ error: 'could not parse the uploaded csv file: bad' }))).toEqual({
      summary: expect.stringMatching(/could not be read/),
      detail: 'could not parse the uploaded csv file: bad',
    });
    expect(describeJobError(t, job({ error: 'the uploaded file has no rows' })).detail).toBeNull();
    expect(describeJobError(t, job({ error: 'prediction failed: ValueError: x' })).summary).toMatch(
      /could not predict/,
    );
    expect(describeJobError(t, job({ error: null })).summary).toMatch(/No error message/);
    expect(
      describeJobError(
        t,
        job({
          error: "prediction failed: column 'age' must be numeric",
          error_details: { code: 'predict_column_not_numeric', params: { column: 'age', value: 'x' } },
        }),
      ),
    ).toEqual({
      summary: 'Column age must be a number, but it has the value "x".',
      detail: "prediction failed: column 'age' must be numeric",
    });
    expect(describeJobError(t, job({ error: 'weird' }))).toEqual({
      summary: 'The batch prediction failed.',
      detail: 'weird',
    });
  });

  it('backs off polling and stops after repeated failures', () => {
    expect(nextPollDelay(0, 1000)).toBe(1000);
    expect(nextPollDelay(1, 1000)).toBe(2000);
    expect(nextPollDelay(2, 1000)).toBe(4000);
    expect(nextPollDelay(MAX_POLL_FAILURES, 1000)).toBe(false);
  });

  it('treats 4xx (except 408 / 429) as errors retrying will not fix', () => {
    expect(isPermanentPollError(httpError(404, 'batch job not found'))).toBe(true);
    expect(isPermanentPollError(httpError(403, 'forbidden'))).toBe(true);
    expect(isPermanentPollError(httpError(408, 'timeout'))).toBe(false);
    expect(isPermanentPollError(httpError(429, 'slow down'))).toBe(false);
    expect(isPermanentPollError(httpError(503, 'down'))).toBe(false);
    expect(isPermanentPollError(new Error('Network Error'))).toBe(false);
  });

  it('only keeps the list polling for recent unfinished jobs', () => {
    const now = Date.parse('2026-11-11T12:00:00Z');
    const recent = job({ status: 'running', created_at: '2026-11-11T11:00:00Z' });
    const stuck = job({ status: 'queued', created_at: new Date(now - STALE_JOB_MS - 1).toISOString() });
    const done = job({ status: 'succeeded', created_at: '2026-11-11T11:59:00Z' });
    expect(hasLiveJob([recent, done], now)).toBe(true);
    expect(hasLiveJob([stuck, done], now)).toBe(false);
    expect(hasLiveJob(undefined, now)).toBe(false);
  });
});
