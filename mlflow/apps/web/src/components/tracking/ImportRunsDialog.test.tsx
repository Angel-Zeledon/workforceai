import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ImportRunsDialog } from './ImportRunsDialog';

const m = vi.hoisted(() => ({
  importMlflow: vi.fn(),
  importWandb: vi.fn(),
  listImports: vi.fn(),
  projects: vi.fn(),
}));
vi.mock('@/api/trackingReports', async (orig) => ({
  ...(await orig<typeof import('@/api/trackingReports')>()),
  trackingReportsApi: {
    importMlflow: (...a: unknown[]) => m.importMlflow(...a),
    importWandb: (...a: unknown[]) => m.importWandb(...a),
    listImports: (...a: unknown[]) => m.listImports(...a),
  },
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  projectsApi: { list: (...a: unknown[]) => m.projects(...a) },
}));

const JOB = {
  id: 'j1',
  workspace_id: 'w1',
  project_id: 'p1',
  kind: 'mlflow',
  source: 'https://tracking.example.com',
  status: 'queued',
  options: {},
  counts: {},
  error: null,
  created_by: 'u1',
  started_at: null,
  finished_at: null,
  created_at: '2026-12-02T10:00:00Z',
};

function renderDialog() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ImportRunsDialog open onClose={() => undefined} wsId="w1" projectId="p1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('ImportRunsDialog', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    m.importMlflow.mockReset().mockResolvedValue(JOB);
    m.importWandb.mockReset().mockResolvedValue({ ...JOB, kind: 'wandb', source: 'runs.csv' });
    m.listImports.mockReset().mockResolvedValue([]);
    m.projects.mockReset().mockResolvedValue([{ id: 'p1', name: 'Churn' }, { id: 'p2', name: 'Fraud' }]);
  });

  it('has the two ways to import as tabs', async () => {
    renderDialog();
    expect(await screen.findByRole('tab', { name: 'From a tracking server' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: 'From W&B export files' })).toHaveAttribute('aria-selected', 'false');
  });

  it('needs a valid address before it can start', async () => {
    renderDialog();
    const start = await screen.findByRole('button', { name: 'Start import' });
    expect(start).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Server address'), 'not a url');
    expect(start).toBeDisabled();
    await userEvent.clear(screen.getByLabelText('Server address'));
    await userEvent.type(screen.getByLabelText('Server address'), 'https://tracking.example.com');
    expect(start).toBeEnabled();
  });

  it('sends the server import as JSON with the options chosen', async () => {
    renderDialog();
    await userEvent.type(await screen.findByLabelText('Server address'), 'https://tracking.example.com');
    await userEvent.type(screen.getByLabelText(/^Access token/), 's3cret-token');
    await userEvent.type(screen.getByLabelText(/^Experiments/), 'churn, fraud ,');
    await userEvent.clear(screen.getByLabelText('Most runs to import'));
    await userEvent.type(screen.getByLabelText('Most runs to import'), '250');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Include files' }));
    await userEvent.click(screen.getByRole('button', { name: 'Start import' }));
    await waitFor(() => expect(m.importMlflow).toHaveBeenCalledTimes(1));
    expect(m.importMlflow).toHaveBeenCalledWith('w1', {
      url: 'https://tracking.example.com',
      token: 's3cret-token',
      project_id: 'p1',
      experiment_names: ['churn', 'fraud'],
      max_runs: 250,
      include_artifacts: true,
      include_models: false,
    });
  });

  it('leaves out the token and experiments when they are empty and caps the run count', async () => {
    renderDialog();
    await userEvent.type(await screen.findByLabelText('Server address'), 'http://localhost:5000');
    await userEvent.clear(screen.getByLabelText('Most runs to import'));
    await userEvent.type(screen.getByLabelText('Most runs to import'), '99999');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Start import' })).toBeEnabled()); // the project loads after the form
    await userEvent.click(screen.getByRole('button', { name: 'Start import' }));
    await waitFor(() => expect(m.importMlflow).toHaveBeenCalled());
    const body = m.importMlflow.mock.calls[0]![1];
    expect(body).not.toHaveProperty('token');
    expect(body).not.toHaveProperty('experiment_names');
    expect(body.max_runs).toBe(5000);
  });

  it('keeps the token in a password box, out of browser storage, and clears it once sent', async () => {
    renderDialog();
    const token = await screen.findByLabelText(/^Access token/);
    expect(token).toHaveAttribute('type', 'password');
    await userEvent.type(screen.getByLabelText('Server address'), 'https://tracking.example.com');
    await userEvent.type(token, 's3cret-token');
    expect(JSON.stringify({ ...localStorage })).not.toContain('s3cret-token');
    expect(JSON.stringify({ ...sessionStorage })).not.toContain('s3cret-token');
    await userEvent.click(screen.getByRole('button', { name: 'Start import' }));
    await waitFor(() => expect(m.importMlflow).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByLabelText(/^Access token/)).toHaveValue(''));
    expect(JSON.stringify({ ...localStorage })).not.toContain('s3cret-token');
    expect(JSON.stringify({ ...sessionStorage })).not.toContain('s3cret-token');
    expect(document.body.innerHTML).not.toContain('s3cret-token');
  });

  it('clears the token even when the server refuses the import', async () => {
    m.importMlflow.mockRejectedValue(new Error('boom'));
    renderDialog();
    await userEvent.type(await screen.findByLabelText('Server address'), 'https://tracking.example.com');
    await userEvent.type(screen.getByLabelText(/^Access token/), 's3cret-token');
    await userEvent.click(screen.getByRole('button', { name: 'Start import' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByLabelText(/^Access token/)).toHaveValue('');
  });

  it('uploads the W&B files for the chosen project', async () => {
    renderDialog();
    await userEvent.click(await screen.findByRole('tab', { name: 'From W&B export files' }));
    const upload = screen.getByRole('button', { name: 'Upload and import' });
    expect(upload).toBeDisabled();
    const csv = new File(['name,lr\nr1,0.1'], 'runs.csv', { type: 'text/csv' });
    const h1 = new File(['[]'], 'r1.json', { type: 'application/json' });
    const h2 = new File(['[]'], 'r2.json', { type: 'application/json' });
    await userEvent.upload(screen.getByLabelText('Runs table (CSV)'), csv);
    await userEvent.upload(screen.getByLabelText('History files (JSON)'), [h1, h2]);
    await userEvent.selectOptions(screen.getByLabelText('Project'), 'p2');
    await userEvent.click(upload);
    await waitFor(() => expect(m.importWandb).toHaveBeenCalledTimes(1));
    const [ws, input] = m.importWandb.mock.calls[0]!;
    expect(ws).toBe('w1');
    expect(input.project_id).toBe('p2');
    expect(input.runs_csv).toBe(csv);
    expect(input.history).toEqual([h1, h2]);
  });

  it('accepts history files alone', async () => {
    renderDialog();
    await userEvent.click(await screen.findByRole('tab', { name: 'From W&B export files' }));
    await userEvent.upload(screen.getByLabelText('History files (JSON)'), new File(['[]'], 'r1.json'));
    expect(screen.getByRole('button', { name: 'Upload and import' })).toBeEnabled();
  });

  it('lists the jobs with status and counts, and keeps polling until they finish', async () => {
    m.listImports
      .mockResolvedValueOnce([{ ...JOB, status: 'running', counts: { runs: 4 } }])
      .mockResolvedValue([{ ...JOB, status: 'succeeded', counts: { runs: 12, metrics: 3400, skipped: 1 }, error: null }]);
    renderDialog();
    const job = await screen.findByTestId('import-job');
    expect(job).toHaveTextContent('Running');
    expect(job).toHaveTextContent('https://tracking.example.com');
    expect(job).toHaveTextContent('Runs: 4');
    await waitFor(() => expect(screen.getByTestId('import-job')).toHaveTextContent('Done'), { timeout: 5000 });
    expect(screen.getByTestId('import-job')).toHaveTextContent('Runs: 12');
    expect(screen.getByTestId('import-job')).toHaveTextContent('Skipped: 1');
  }, 12_000);

  it('shows why a job failed', async () => {
    m.listImports.mockResolvedValue([{ ...JOB, status: 'failed', error: 'The server answered 401' }]);
    renderDialog();
    expect(await screen.findByText('The server answered 401')).toBeInTheDocument();
    expect(screen.getByTestId('import-job')).toHaveTextContent('Failed');
  });

  it('shows the evaluation cap of imports with the limit in the message', async () => {
    m.importMlflow.mockRejectedValue({
      response: {
        status: 429,
        data: {
          detail: 'This workspace can start at most 5 imports a day',
          code: 'tracking_import_limit_per_day',
          params: { max: 5 },
        },
      },
    });
    renderDialog();
    await userEvent.type(await screen.findByLabelText('Server address'), 'https://tracking.example.com');
    await userEvent.click(screen.getByRole('button', { name: 'Start import' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/at most 5 imports a day/);
  });
});
