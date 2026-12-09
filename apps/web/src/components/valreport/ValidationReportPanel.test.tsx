import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ValidationReportPanel } from './ValidationReportPanel';
import type { Report, ReportJob, ReportOptions, Results, TrialReports } from './valreportTypes';

const api = vi.hoisted(() => ({
  trialReports: vi.fn(),
  createForTrial: vi.fn(),
  get: vi.fn(),
  patch: vi.fn(),
  run: vi.fn(),
  finalize: vi.fn(),
  remove: vi.fn(),
  exportFile: vi.fn(),
  job: vi.fn(),
  cancelJob: vi.fn(),
}));

vi.mock('./valreportApi', () => ({ valreportApi: api }));

const LIMIT = { direction: 'higher' as const, green: 0.7, amber: 0.6 };

const OPTIONS: ReportOptions = {
  supported: true,
  reason: null,
  task: 'classification',
  target: 'y',
  classes: ['bad', 'good'],
  default_positive_class: 'bad',
  decision_threshold: null,
  date_column: 'open_date',
  columns: [
    { column: 'seg', kind: 'categorical', n_unique: 3, is_input: true },
    { column: 'a', kind: 'numeric', n_unique: 900, is_input: true },
  ],
  thresholds: { auc: LIMIT, ks: { direction: 'higher', green: 0.3, amber: 0.2 }, psi_score: { direction: 'lower', green: 0.1, amber: 0.25 } },
  tests: { classification: ['auc', 'ks', 'psi_score'], regression: [] },
  max_segment_columns: 5,
  max_text: 8000,
  data_sources: [{ id: 'ds1', name: 'Q3 applications', kind: 'csv_upload' }],
};

const RESULTS: Results = {
  version: 1,
  kind: 'validation',
  computed_at: '2026-12-09T10:00:00+00:00',
  task: 'classification',
  model: { positive_class: 'bad', decision_threshold: null },
  data: { samples: [{ sample: 'holdout', rows: 600, target_rate: 0.21 }], missing: [], exclusions: { rows_without_target: 0 } },
  performance: { holdout: { rows: 600, auc: 0.81, gini: 0.62, ks: 0.47 } },
  calibration: null,
  rank_ordering: null,
  stability: { score: null, variables: [{ column: 'a', psi: 0.31 }], comparison: 'holdout' },
  segments: [],
  sensitivity: null,
  override: null,
  thresholds: {},
  tests: [
    { key: 'auc', value: 0.81, light: 'green', reason: null, gini: 0.62, ...LIMIT },
    { key: 'psi_score', value: null, light: 'grey', reason: 'not_enough_rows', direction: 'lower', green: 0.1, amber: 0.25 },
  ],
  overall: 'green',
};

const SUMMARY = {
  id: 'r1',
  kind: 'validation' as const,
  status: 'draft' as const,
  version: 1,
  title: 'Retail scorecard',
  trial_id: 't1',
  deployment_id: null,
  artifact_sha256: 'f'.repeat(64),
  overall: 'green' as const,
  computed_at: '2026-12-09T10:00:00+00:00',
  created_at: '2026-12-09T09:00:00+00:00',
  created_by: 'Ana',
  finalized_at: null,
  finalized_by: null,
  content_sha256: null,
  integrity_ok: null,
};

const REPORT: Report = {
  ...SUMMARY,
  texts: { scope: 'Cards', purpose: null, methodology_notes: null, limitations: null, assumptions: null, conclusion: null },
  config: {},
  results: RESULTS,
};

const JOB: ReportJob = {
  id: 'j1',
  mode: 'validation',
  report_id: 'r1',
  deployment_id: null,
  status: 'queued',
  progress: { phase: 'queued', done: 0, total: 4 },
  error: null,
  result: null,
  created_at: '2026-12-09T10:00:00+00:00',
  started_at: null,
  finished_at: null,
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ValidationReportPanel scope={{ kind: 'trial', runId: 'run1', trialId: 't1' }} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  const list: TrialReports = { items: [{ ...SUMMARY, lights: { green: 1, amber: 0, red: 0, grey: 1 } }], options: OPTIONS, can_write: true };
  api.trialReports.mockResolvedValue(list);
  api.get.mockResolvedValue(REPORT);
  api.run.mockResolvedValue(JOB);
  api.job.mockResolvedValue({ ...JOB, status: 'succeeded', result: { report_id: 'r1', overall: 'green' } });
  api.patch.mockImplementation((_id: string, body: { texts?: Record<string, string> }) =>
    Promise.resolve({ ...REPORT, texts: { ...REPORT.texts, ...body.texts } }),
  );
});

describe('ValidationReportPanel', () => {
  it('lists versions and shows each test with its light, limits and grey reason', async () => {
    mount();
    expect(await screen.findByText('Retail scorecard')).toBeInTheDocument();
    const summary = await screen.findByRole('table', { name: 'Summary of tests' });
    const rows = within(summary).getAllByRole('row');
    expect(rows[1]).toHaveTextContent('Discrimination (AUC)');
    expect(rows[1]).toHaveTextContent('Green');
    expect(rows[1]).toHaveTextContent('Gini 0.62');
    expect(rows[1]).toHaveTextContent('>= 0.7 / >= 0.6');
    expect(rows[2]).toHaveTextContent('Not measured');
    expect(rows[2]).toHaveTextContent('Too few rows to compare.');
    expect(rows[2]).toHaveTextContent('< 0.1 / < 0.25');
    expect(screen.getByRole('table', { name: 'Variables' })).toHaveTextContent('0.31');
  });

  it('cannot finalize without a conclusion, and saves edits before running', async () => {
    const user = userEvent.setup();
    mount();
    const finalize = await screen.findByRole('button', { name: 'Finalize' });
    expect(finalize).toBeDisabled();
    await user.type(screen.getByPlaceholderText(/your conclusion/i), 'Fit for use.');
    expect(finalize).toBeEnabled();
    await user.click(screen.getByRole('button', { name: /run tests again/i }));
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('r1', 'en'));
    expect(api.patch).toHaveBeenCalledWith(
      'r1',
      expect.objectContaining({ texts: expect.objectContaining({ conclusion: 'Fit for use.', scope: 'Cards' }) }),
    );
  });

  it('a final report is read-only and offers a new version', async () => {
    api.get.mockResolvedValue({
      ...REPORT,
      status: 'final',
      finalized_at: '2026-12-09T11:00:00+00:00',
      finalized_by: 'Ana',
      content_sha256: 'a'.repeat(64),
      integrity_ok: true,
    });
    mount();
    expect(await screen.findByText(/new version from this one/i)).toBeInTheDocument();
    expect(screen.getByText('Content matches its hash')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^finalize$/i })).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText(/your conclusion/i)).toBeDisabled();
  });

  it('explains why a model cannot get a report', async () => {
    api.trialReports.mockResolvedValue({
      items: [],
      options: { ...OPTIONS, supported: false, reason: 'valreport_needs_two_classes', reason_params: { classes: 3 } },
      can_write: true,
    });
    mount();
    expect(await screen.findByText(/two classes/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /new report/i })).not.toBeInTheDocument();
  });
});

describe('ValidationReportPanel background run', () => {
  it('shows the phase of a running computation and cancels it', async () => {
    const user = userEvent.setup();
    const running: ReportJob = { ...JOB, status: 'running', progress: { phase: 'tests', done: 2, total: 4 } };
    api.get.mockResolvedValue({ ...REPORT, job: running });
    api.job.mockResolvedValue(running);
    api.cancelJob.mockResolvedValue({ ...running, status: 'cancelled', progress: { ...running.progress, phase: 'cancelled' } });
    mount();
    expect(await screen.findByText('Computing the tests...')).toBeInTheDocument();
    expect(screen.getByText('step 3 of 4')).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: 'Progress of the tests' })).toHaveAttribute('aria-valuenow', '50');
    expect(screen.getByRole('button', { name: /running tests/i })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(api.cancelJob).toHaveBeenCalledWith('j1'));
    expect(await screen.findByText(/Nothing was saved/)).toBeInTheDocument();
  });

  it('explains a failed computation with its error code', async () => {
    api.get.mockResolvedValue({
      ...REPORT,
      job: {
        ...JOB,
        status: 'failed',
        error: { code: 'valreport_source_missing_columns', message: 'x', params: { columns: 'b' } },
      },
    });
    mount();
    expect(await screen.findByText(/The tests did not finish\..*lacks columns the model needs: b/)).toBeInTheDocument();
  });
});
