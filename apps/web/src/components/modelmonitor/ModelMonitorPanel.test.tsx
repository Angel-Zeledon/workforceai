import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { MonitorAlert, MonitorState, MonitorWindow } from '@/api/modelMonitor';
import { ModelMonitorPanel } from './ModelMonitorPanel';

const getMock = vi.fn();
const saveMock = vi.fn();
const runMock = vi.fn();
const windowsMock = vi.fn();
const alertsMock = vi.fn();
const ackMock = vi.fn();
const formulaMock = vi.fn();
const truthMock = vi.fn();

vi.mock('@/api/modelMonitor', () => ({
  modelMonitorApi: {
    get: (...a: unknown[]) => getMock(...a),
    save: (...a: unknown[]) => saveMock(...a),
    run: (...a: unknown[]) => runMock(...a),
    windows: (...a: unknown[]) => windowsMock(...a),
    alerts: (...a: unknown[]) => alertsMock(...a),
    acknowledge: (...a: unknown[]) => ackMock(...a),
    validateFormula: (...a: unknown[]) => formulaMock(...a),
    groundTruthSummary: (...a: unknown[]) => truthMock(...a),
  },
}));
vi.mock('@/api/endpoints', () => ({
  deploymentsApi: {
    endpoint: vi.fn().mockResolvedValue({
      url: 'https://api.example.com/api/v1/deployments/churn/predict',
      columns: [
        { name: 'income', dtype: 'float64' },
        { name: 'region', dtype: 'object' },
      ],
    }),
  },
}));

const STATE: MonitorState = {
  deployment_id: 'd-1',
  configured: true,
  task: 'classification',
  config: {
    enabled: false,
    granularity: 'day',
    lookback_windows: 30,
    baseline: { kind: 'training' },
    label_delay_hours: 0,
    min_labelled: 30,
    min_rows: 100,
    segments: [],
    custom_metrics: [],
    rules: [],
    explain_sample_rate: 0,
    explain_max_per_day: 200,
  },
  catalog: [
    { metric: 'prediction_psi', family: 'prediction_drift', needs_labels: false },
    { metric: 'accuracy', family: 'performance', needs_labels: true },
    { metric: 'error_rate', family: 'quality', needs_labels: false },
  ],
  limits: {
    max_segments: 3,
    max_custom_metrics: 10,
    max_rules: 20,
    max_lookback_windows: 90,
    max_label_delay_hours: 2160,
    max_explain_sample_rate: 0.2,
    max_explain_per_day: 2000,
    max_logs_per_window: 5000,
    ground_truth_max_per_call: 5000,
    formula_max_length: 300,
  },
  baseline: { kind: 'training', rows: 800, built_at: '2026-11-01T00:00:00Z', fallback: false, has_attribution: false },
  schedule: null,
  last_run_at: '2026-11-02T10:00:00Z',
  last_status: 'ok',
  last_error: null,
  open_alerts: 1,
};

const win = (day: number, perf: 'final' | 'provisional', acc: number): MonitorWindow => ({
  id: `w${day}`,
  granularity: 'day',
  window_start: `2026-11-0${day}T00:00:00Z`,
  window_end: `2026-11-0${day + 1}T00:00:00Z`,
  status: 'closed',
  perf_status: perf,
  n_logs: 10,
  n_rows: 200,
  n_labelled: 80,
  metrics: { prediction_psi: 0.05 * day, accuracy: acc, label_coverage: 0.4, error_rate: 0.01 },
  details: { top_drift: ['income'], features: { income: { psi: 0.31 } }, performance: { status: perf, final_at: '2026-11-05T00:00:00Z', n_labelled: 80 } },
});

const ALERT: MonitorAlert = {
  id: 'a-1',
  deployment_id: 'd-1',
  rule_id: 'r-1',
  rule_name: 'Drift too high',
  metric: 'prediction_psi',
  comparator: 'gt',
  threshold: 0.2,
  status: 'open',
  last_value: 0.31,
  occurrences: 2,
  first_window_start: '2026-11-01T00:00:00Z',
  last_window_start: '2026-11-02T00:00:00Z',
  first_seen_at: '2026-11-02T00:00:00Z',
  last_seen_at: '2026-11-03T00:00:00Z',
  acknowledged_at: null,
  resolved_at: null,
  notifications: {},
  retrain: false,
};

function mount(props: Partial<{ canWrite: boolean; canAdmin: boolean }> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ModelMonitorPanel deploymentId="d-1" canWrite canAdmin {...props} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getMock.mockResolvedValue(STATE);
  windowsMock.mockResolvedValue({ granularity: 'day', windows: [win(1, 'final', 0.9), win(2, 'provisional', 0.88)] });
  alertsMock.mockResolvedValue([ALERT]);
  truthMock.mockResolvedValue({ total: 12, last_received_at: '2026-11-02T00:00:00Z', logged_calls: 40, recent_windows: [], id_format: '' });
});

describe('<ModelMonitorPanel>', () => {
  it('renders the server defaults, the baseline and the last check', async () => {
    mount();
    expect(await screen.findByText('Window size')).toBeInTheDocument();
    expect(screen.getByLabelText('Windows to keep in view')).toHaveValue(30);
    expect(screen.getByRole('switch', { name: 'Monitoring on' })).toHaveAttribute('aria-checked', 'false');
    expect(screen.getByTestId('baseline-info')).toHaveTextContent('Training data');
    expect(screen.getByTestId('run-status')).toHaveTextContent('Healthy');
  });

  it('saves the settings with only the keys the server knows', async () => {
    saveMock.mockResolvedValue({ ...STATE, config: { ...STATE.config, enabled: true, label_delay_hours: 24 } });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('switch', { name: 'Monitoring on' }));
    const delay = screen.getByLabelText(/Real answers arrive after/);
    await user.clear(delay);
    await user.type(delay, '24');
    await user.click(screen.getAllByRole('button', { name: 'Save settings' })[0]!);
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(1));
    const [id, body] = saveMock.mock.calls[0]!;
    expect(id).toBe('d-1');
    expect(body).toMatchObject({ enabled: true, label_delay_hours: 24, granularity: 'day', baseline: { kind: 'training' }, rules: [] });
    expect(Object.keys(body).sort()).toEqual(
      ['baseline', 'custom_metrics', 'enabled', 'explain_max_per_day', 'explain_sample_rate', 'granularity', 'label_delay_hours', 'lookback_windows', 'min_labelled', 'min_rows', 'rules', 'segments', 'text_columns', 'embedding_columns'].sort(),
    );
  });

  it('shows open alerts and acknowledges one', async () => {
    ackMock.mockResolvedValue({ ...ALERT, status: 'acknowledged' });
    const user = userEvent.setup();
    mount();
    const row = await screen.findByTestId('alert-row');
    expect(within(row).getByText('Drift too high')).toBeInTheDocument();
    expect(row).toHaveTextContent('Prediction PSI was 0.31');
    await user.click(within(row).getByRole('button', { name: 'Acknowledge' }));
    await waitFor(() => expect(ackMock).toHaveBeenCalledWith('a-1'));
  });

  it('marks windows whose results are still provisional', async () => {
    mount();
    expect(await screen.findByTestId('provisional-note')).toBeInTheDocument();
    expect(document.querySelectorAll('circle[data-provisional="true"]').length).toBeGreaterThan(0);
    expect(screen.getByTestId('top-drift')).toHaveTextContent('income');
  });

  it('shows the failure message when a formula cannot be used', async () => {
    getMock.mockResolvedValue({ ...STATE, config: { ...STATE.config, custom_metrics: [{ name: 'yes_rate', formula: 'rate(prediction ==' }] } });
    formulaMock.mockRejectedValue(new Error('the formula is not valid'));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Check formula' }));
    expect(await screen.findByTestId('formula-error')).toHaveTextContent('the formula is not valid');
    expect(formulaMock).toHaveBeenCalledWith('d-1', 'rate(prediction ==');
  });

  it('shows the preview when a formula works', async () => {
    getMock.mockResolvedValue({ ...STATE, config: { ...STATE.config, custom_metrics: [{ name: 'yes_rate', formula: 'rate(prediction == "yes")' }] } });
    formulaMock.mockResolvedValue({ ok: true, metrics: [], columns: ['prediction'], uses_labels: false, preview: 0.42, preview_window_start: null });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Check formula' }));
    expect(await screen.findByTestId('formula-ok')).toHaveTextContent('0.42');
  });

  it('shows the real-answers request as plain HTTP', async () => {
    mount();
    const box = await screen.findByTestId('ground-truth');
    await waitFor(() => expect(box).toHaveTextContent('/deployments/d-1/ground-truth'));
    expect(box).toHaveTextContent('curl -X POST');
    expect(box.textContent ?? '').not.toMatch(/sdk|pycaret|python/i);
    expect(await screen.findByTestId('ground-truth-summary')).toHaveTextContent('12');
  });

  it('lets a non-admin read but not change the settings', async () => {
    mount({ canAdmin: false, canWrite: true });
    expect(await screen.findByText(/Only workspace admins/)).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Monitoring on' })).toBeDisabled();
    expect(screen.getAllByRole('button', { name: 'Save settings' })[0]).toBeDisabled();
  });
});
