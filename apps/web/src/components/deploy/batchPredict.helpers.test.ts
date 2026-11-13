import { describe, expect, it } from 'vitest';
import type { BatchJob } from '@/api/types';
import {
  columnIssues,
  describeJobError,
  formatBytes,
  isSupportedBatchFile,
  isTerminal,
  resultFilename,
  templateCsv,
  uploadErrorMessage,
} from './batchPredict.helpers';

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

  it('formats byte sizes', () => {
    expect(formatBytes(null)).toBe('');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB');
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
    expect(uploadErrorMessage(httpError(413, 'upload exceeds 64 MB cap'))).toBe(
      'The file is too large. The upload limit is 64 MB.',
    );
    expect(uploadErrorMessage(httpError(415, 'unsupported file type'))).toMatch(/not supported/);
    expect(uploadErrorMessage(httpError(400, 'uploaded file is empty'))).toBe('The file is empty.');
    expect(uploadErrorMessage(httpError(409, "deployment status is 'paused'; cannot serve"))).toMatch(
      /not active/,
    );
    expect(uploadErrorMessage(httpError(500, 'kaboom'))).toBe('kaboom');
  });

  it('explains non-column job failures', () => {
    expect(describeJobError(job({ error: 'could not parse the uploaded csv file: bad' }))).toEqual({
      summary: expect.stringMatching(/could not be read/),
      detail: 'could not parse the uploaded csv file: bad',
    });
    expect(describeJobError(job({ error: 'the uploaded file has no rows' })).detail).toBeNull();
    expect(describeJobError(job({ error: 'prediction failed: ValueError: x' })).summary).toMatch(
      /could not predict/,
    );
    expect(describeJobError(job({ error: null })).summary).toMatch(/No error message/);
    expect(describeJobError(job({ error: 'weird' }))).toEqual({
      summary: 'The batch prediction failed.',
      detail: 'weird',
    });
  });
});
