import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { BatchJob } from '@/api/types';
import { BatchPredictPanel } from './BatchPredictPanel';

const createMock = vi.fn();
const getMock = vi.fn();
const listMock = vi.fn();
const downloadMock = vi.fn();
const schemaMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  batchPredictionsApi: {
    create: (id: string, file: File, opts: unknown, onProgress?: (f: number) => void) =>
      createMock(id, file, opts, onProgress),
    get: (id: string) => getMock(id),
    list: (id: string, limit: number) => listMock(id, limit),
    download: (id: string, name: string) => downloadMock(id, name),
  },
  pipelinesApi: { inputSchema: (id: string) => schemaMock(id) },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

function job(over: Partial<BatchJob> = {}): BatchJob {
  return {
    id: 'b-1',
    workspace_id: 'w-1',
    deployment_id: 'd-1',
    job_id: 'j-1',
    status: 'queued',
    input_format: 'csv',
    input_filename: 'customers.csv',
    input_bytes: 20,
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

const csv = () => new File(['age,income\n1,2\n'], 'customers.csv', { type: 'text/csv' });

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue([]);
  schemaMock.mockResolvedValue({
    columns: [
      { name: 'age', dtype: 'int' },
      { name: 'income', dtype: 'float' },
    ],
    sample_row: {},
    target: 'churn',
  });
  downloadMock.mockResolvedValue(undefined);
});

async function pickAndRun(user: ReturnType<typeof userEvent.setup>, file = csv()) {
  await user.upload(screen.getByLabelText('File to predict'), file);
  await user.click(screen.getByRole('button', { name: /run batch prediction/i }));
}

describe('BatchPredictPanel', () => {
  it('lists the expected columns before upload', async () => {
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pipelineId="p-1" pollMs={10} />));
    expect(await screen.findByText(/your file needs these 2 columns/i)).toBeInTheDocument();
    expect(screen.getByText('age')).toBeInTheDocument();
    expect(screen.getByText('income')).toBeInTheDocument();
    expect(await screen.findByText('No batch predictions yet.')).toBeInTheDocument();
  });

  it('uploads, polls until done and downloads the result', async () => {
    const user = userEvent.setup();
    createMock.mockImplementation(
      (_id: string, _f: File, _o: unknown, onProgress?: (f: number) => void) => {
        onProgress?.(0.5);
        return Promise.resolve(job());
      },
    );
    getMock
      .mockResolvedValueOnce(job({ status: 'running' }))
      .mockResolvedValue(
        job({
          status: 'succeeded',
          n_rows: 1200,
          output_filename: 'customers_predictions.csv',
          download_url: '/api/v1/batch-jobs/b-1/download',
        }),
      );
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));

    await pickAndRun(user);
    expect(createMock).toHaveBeenCalledWith('d-1', expect.any(File), { ignoreExtraColumns: true }, expect.any(Function));

    // While queued / running there is no made-up percentage. (findBy asserts it rendered; with a
    // 10 ms poll the row can already be replaced by the result before a follow-up expect runs.)
    await screen.findByText(/waiting to start|predicting/i);

    expect(await screen.findByText('1,200 rows predicted')).toBeInTheDocument();
    expect(getMock).toHaveBeenCalledWith('b-1');
    await user.click(screen.getByRole('button', { name: /download result/i }));
    expect(downloadMock).toHaveBeenCalledWith('b-1', 'customers_predictions.csv');
    // Step state is announced in text, not only by the check mark (WCAG 1.3.1).
    const steps = screen.getByRole('list', { name: /progress/i });
    expect(within(steps).getAllByText('(completed)')).toHaveLength(3);
  });

  it('names missing and extra columns and can rerun ignoring the extras', async () => {
    const user = userEvent.setup();
    createMock.mockResolvedValue(job());
    getMock.mockResolvedValue(
      job({
        status: 'failed',
        error: 'input does not match the model schema',
        error_details: { missing_columns: ['income'], extra_columns: ['notes', 'id'], expected_columns: ['age', 'income'] },
      }),
    );
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await pickAndRun(user);

    expect(await screen.findByText(/columns do not match the model/i)).toBeInTheDocument();
    const alert = screen.getByText(/columns do not match the model/i).closest('[role="alert"]') as HTMLElement;
    expect(within(alert).getByText(/missing columns \(1\)/i)).toBeInTheDocument();
    expect(within(alert).getByText('income')).toBeInTheDocument();
    expect(within(alert).getByText(/extra columns \(2\)/i)).toBeInTheDocument();
    expect(within(alert).getByText('notes')).toBeInTheDocument();
    expect(within(alert).getByText('id')).toBeInTheDocument();
    // Missing columns cannot be fixed by ignoring extras, so no shortcut is offered.
    expect(screen.queryByRole('button', { name: /ignoring extra columns/i })).toBeNull();
    const steps = screen.getByRole('list', { name: /progress/i });
    expect(within(steps).getByText('(failed)')).toBeInTheDocument();
    expect(within(steps).getAllByText('(completed)')).toHaveLength(1);
  });

  it('lists the ignored columns after the job and keeps the strict choice', async () => {
    const user = userEvent.setup();
    createMock.mockResolvedValue(job());
    getMock.mockResolvedValue(
      job({
        status: 'succeeded',
        n_rows: 3,
        output_filename: 'o.csv',
        download_url: '/x',
        ignored_columns: ['customer_id', 'notes'],
      }),
    );
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    expect(screen.getByRole('checkbox', { name: /ignore extra columns/i })).toBeChecked();
    await pickAndRun(user);
    expect(await screen.findByText(/Ignored 2 columns the model does not use/)).toBeInTheDocument();
    expect(screen.getByText('customer_id')).toBeInTheDocument();
    expect(screen.getByText('notes')).toBeInTheDocument();
  });

  it('sends the strict choice when the box is unticked', async () => {
    const user = userEvent.setup();
    createMock.mockResolvedValue(job());
    getMock.mockResolvedValue(job({ status: 'succeeded', n_rows: 1, download_url: '/x' }));
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await user.click(screen.getByRole('checkbox', { name: /ignore extra columns/i }));
    await pickAndRun(user);
    expect(createMock).toHaveBeenCalledWith('d-1', expect.any(File), { ignoreExtraColumns: false }, expect.any(Function));
    // An API without ignored_columns shows no ignored-columns note.
    expect(await screen.findByText('1 row predicted')).toBeInTheDocument();
    expect(screen.queryByText(/Ignored \d+ column/)).toBeNull();
  });

  it('offers a one-click rerun when only extra columns are the problem', async () => {
    const user = userEvent.setup();
    createMock.mockResolvedValueOnce(job()).mockResolvedValueOnce(job({ id: 'b-2' }));
    getMock.mockImplementation((id: string) =>
      Promise.resolve(
        id === 'b-1'
          ? job({ status: 'failed', error: 'x', error_details: { missing_columns: [], extra_columns: ['notes'] } })
          : job({ id: 'b-2', status: 'succeeded', n_rows: 3, options: { ignore_extra_columns: true } }),
      ),
    );
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await pickAndRun(user);

    await user.click(await screen.findByRole('button', { name: /run again ignoring extra columns/i }));
    expect(createMock).toHaveBeenLastCalledWith('d-1', expect.any(File), { ignoreExtraColumns: true }, expect.any(Function));
    expect(await screen.findByText('3 rows predicted')).toBeInTheDocument();
  });

  it('explains other failures in plain language', async () => {
    const user = userEvent.setup();
    createMock.mockResolvedValue(job());
    getMock.mockResolvedValue(job({ status: 'failed', error: 'could not parse the uploaded csv file: bad bytes' }));
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await pickAndRun(user);
    expect(await screen.findByText(/file could not be read/i)).toBeInTheDocument();
    expect(screen.getByText('Technical details')).toBeInTheDocument();
  });

  it('rejects unsupported files before uploading', async () => {
    const user = userEvent.setup({ applyAccept: false });
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await user.upload(screen.getByLabelText('File to predict'), new File(['{}'], 'data.json'));
    expect(await screen.findByText(/"data.json" is not a supported file/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /run batch prediction/i })).toBeDisabled();
    expect(createMock).not.toHaveBeenCalled();
  });

  it('shows a readable message when the upload is refused', async () => {
    const user = userEvent.setup();
    createMock.mockRejectedValue(
      Object.assign(new Error('Request failed with status code 413'), {
        isAxiosError: true,
        response: { status: 413, data: { detail: 'upload exceeds 64 MB cap' } },
      }),
    );
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await pickAndRun(user);
    expect(await screen.findByText('The file is too large. The upload limit is 64 MB.')).toBeInTheDocument();
  });

  it('blocks uploads on an inactive deployment', async () => {
    render(wrap(<BatchPredictPanel deploymentId="d-1" active={false} pollMs={10} />));
    expect(screen.getByText(/this deployment is not active/i)).toBeInTheDocument();
    expect(screen.getByLabelText('File to predict')).toBeDisabled();
  });

  it('downloads a finished job from the recent list', async () => {
    const user = userEvent.setup();
    listMock.mockResolvedValue([
      job({ id: 'b-9', status: 'succeeded', n_rows: 10, output_filename: 'old_predictions.csv', input_filename: 'old.csv' }),
    ]);
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await user.click(await screen.findByRole('button', { name: /download predictions for old.csv/i }));
    await waitFor(() => expect(downloadMock).toHaveBeenCalledWith('b-9', 'old_predictions.csv'));
  });

  it('backs off and stops polling the job after repeated errors, then offers Retry', async () => {
    const user = userEvent.setup();
    createMock.mockResolvedValue(job());
    getMock.mockRejectedValue(new Error('Network Error'));
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await pickAndRun(user);

    const retry = await screen.findByRole('button', { name: 'Retry' });
    expect(getMock).toHaveBeenCalledTimes(3);
    expect(screen.getByText(/could not load this job's status: network error/i)).toBeInTheDocument();
    // No spinner pretending the job is still being followed.
    expect(screen.queryByRole('progressbar')).toBeNull();
    // Polling has really stopped: no further requests.
    await new Promise((r) => setTimeout(r, 150));
    expect(getMock).toHaveBeenCalledTimes(3);

    getMock.mockResolvedValue(job({ status: 'succeeded', n_rows: 5 }));
    await user.click(retry);
    expect(await screen.findByText('5 rows predicted')).toBeInTheDocument();
    expect(getMock).toHaveBeenCalledTimes(4);
  });

  it('stops polling at once when the job is gone (404)', async () => {
    const user = userEvent.setup();
    createMock.mockResolvedValue(job());
    getMock.mockRejectedValue(
      Object.assign(new Error('Request failed with status code 404'), {
        isAxiosError: true,
        response: { status: 404, data: { detail: 'batch job not found' } },
      }),
    );
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    await pickAndRun(user);
    expect(await screen.findByText(/batch job not found/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 100));
    expect(getMock).toHaveBeenCalledTimes(1);
  });

  it('stops polling the recent list after repeated errors', async () => {
    const user = userEvent.setup();
    listMock
      .mockResolvedValueOnce([job({ id: 'b-7', status: 'running', created_at: new Date().toISOString() })])
      .mockRejectedValue(new Error('Network Error'));
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={5} />));
    const retry = await screen.findByRole('button', { name: 'Retry' }, { timeout: 2000 });
    // 1 success + MAX_POLL_FAILURES (3) failed polls, then nothing more.
    expect(listMock).toHaveBeenCalledTimes(4);
    await new Promise((r) => setTimeout(r, 150));
    expect(listMock).toHaveBeenCalledTimes(4);
    // The last known rows stay visible next to the error.
    expect(screen.getByRole('list', { name: 'Recent batch jobs' })).toBeInTheDocument();

    listMock.mockResolvedValue([]);
    await user.click(retry);
    await waitFor(() => expect(listMock).toHaveBeenCalledTimes(5));
  });

  it('does not keep polling the list for a job stuck for hours', async () => {
    listMock.mockResolvedValue([
      job({ id: 'b-8', status: 'queued', created_at: '2020-01-01T00:00:00Z' }),
    ]);
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={5} />));
    expect(await screen.findByText('Waiting to start')).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 100));
    expect(listMock).toHaveBeenCalledTimes(1);
  });

  it('shows why a failed job failed in the recent list', async () => {
    listMock.mockResolvedValue([
      job({
        id: 'b-3',
        status: 'failed',
        error: 'x',
        error_details: { missing_columns: ['age'], extra_columns: [] },
      }),
    ]);
    render(wrap(<BatchPredictPanel deploymentId="d-1" active pollMs={10} />));
    expect(await screen.findByText("The file's columns do not match the model")).toBeInTheDocument();
  });
});
