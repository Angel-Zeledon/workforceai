import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Backtest } from '@/api/backtest';
import { BacktestPanel } from './BacktestPanel';
import { canRetrain, isFraction, targetKey, warningParams } from './backtest.helpers';

const list = vi.fn();
const get = vi.fn();
const start = vi.fn();
const retrain = vi.fn();
const preflight = vi.fn();
const sources = vi.fn();

vi.mock('@/api/backtest', async (orig) => ({
  ...(await orig<typeof import('@/api/backtest')>()),
  backtestApi: {
    list: (t: unknown) => list(t),
    get: (id: string) => get(id),
    start: (t: unknown, b: unknown) => start(t, b),
    preflight: (t: unknown, b: unknown) => preflight(t, b),
    retrain: (id: string, c: boolean, m: string) => retrain(id, c, m),
  },
}));
vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: (ws: string) => sources(ws), uploadCsv: vi.fn() },
}));

const TARGET = { kind: 'trial', runId: 'r1', trialId: 't1' } as const;

const PRE = {
  ok: true,
  rows: 310,
  rows_labelled: 300,
  needed: 30,
  small: false,
  target: 'y',
  missing_columns: [],
  extra_columns: [],
  errors: [],
  warnings: [],
};

function job(over: Partial<Backtest> = {}, status = 'worse'): Backtest {
  return {
    id: 'b1',
    kind: 'trial',
    run_id: 'r1',
    trial_id: 't1',
    deployment_id: null,
    data_source_id: 'ds1',
    target: 'y',
    positive_class: null,
    status: 'succeeded',
    progress: { phase: 'done' },
    error: null,
    retrain: null,
    created_at: null,
    finished_at: null,
    result: {
      task: 'classification',
      target: 'y',
      subject: { kind: 'trial', name: null },
      metrics: [
        { name: 'AUC', original: 0.9, new: 0.8, delta: -0.1, higher_is_better: true, primary: true },
        { name: 'MAE', original: 2, new: 3, delta: 1, higher_is_better: false, primary: false },
      ],
      primary_metric: 'AUC',
      verdict: {
        status: status as 'worse',
        metric: 'AUC',
        original: 0.9,
        new: 0.8,
        threshold: 0.855,
        margin_pct: 5,
        noise: 0.01,
        rows: 300,
        needed: 30,
        reason: null,
      },
      baseline: null,
      business: { available: false, reason: 'no_decision_rule' },
      drift: { status: 'not_enough_rows', rows: 300, needed: 500 },
      positive_class: 'yes',
      data: {
        rows_total: 310,
        rows_scored: 300,
        rows_without_outcome: 10,
        ignored_columns: [],
        needed: 30,
        small: false,
      },
      warnings: [{ code: 'extra_columns_ignored', params: { columns: ['id', 'x'], count: 2 } }],
    },
    ...over,
  };
}

function setup(canWrite = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <BacktestPanel target={TARGET} workspaceId="w1" canWrite={canWrite} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  sources.mockResolvedValue([{ id: 'ds1', name: 'Fresh data' }]);
  list.mockResolvedValue([]);
  preflight.mockResolvedValue(PRE);
});

describe('BacktestPanel', () => {
  it('shows the verdict with its threshold, the numbers side by side and the warnings', async () => {
    list.mockResolvedValue([job()]);
    get.mockResolvedValue(job());
    setup();
    expect(await screen.findByText(/worse: consider retraining/i)).toBeInTheDocument();
    expect(screen.getByTestId('backtest-verdict-text').textContent).toMatch(/85\.5%/);
    const table = screen.getByTestId('backtest-metrics');
    expect(table.textContent).toMatch(/AUC/);
    expect(table.textContent).toMatch(/90%/);
    expect(table.textContent).toMatch(/80%/);
    expect(table.textContent).toMatch(/lower is better/i);
    expect(screen.getByTestId('backtest-business').textContent).toMatch(/no action rule/i);
    expect(screen.getByTestId('backtest-drift').textContent).toMatch(/at least 500/);
    expect(screen.getByText(/2 extra column\(s\) ignored: id, x/)).toBeInTheDocument();
  });

  it('starts a check with the chosen dataset and outcome column', async () => {
    start.mockResolvedValue(job({ status: 'queued', result: null, progress: { phase: 'queued' } }));
    get.mockResolvedValue(job({ status: 'queued', result: null, progress: { phase: 'queued' } }));
    setup();
    await screen.findByRole('option', { name: 'Fresh data' });
    await userEvent.selectOptions(screen.getByLabelText('New data'), 'ds1');
    await userEvent.type(screen.getByLabelText('Outcome column'), 'churned');
    await userEvent.click(screen.getByRole('button', { name: 'Check the model' }));
    await waitFor(() =>
      expect(start).toHaveBeenCalledWith(TARGET, { data_source_id: 'ds1', target: 'churned' }),
    );
    expect(await screen.findByText(/waiting to start/i)).toBeInTheDocument();
  });

  it('writes a coded failure in the interface language', async () => {
    const failed = job({
      status: 'failed',
      result: null,
      error: { code: 'backtest_target_missing', message: 'x', params: { target: 'y' } },
    });
    list.mockResolvedValue([failed]);
    get.mockResolvedValue(failed);
    setup();
    const alert = await screen.findByTestId('backtest-failed');
    expect(alert.textContent).toMatch(/y/);
    expect(alert.textContent).not.toBe('x');
  });

  it('previews the retrain and starts it only after confirming', async () => {
    list.mockResolvedValue([job()]);
    get.mockResolvedValue(job());
    retrain.mockImplementation((_id: string, confirm: boolean, mode: string) =>
      Promise.resolve({
        status: confirm ? 'started' : 'preview',
        pipeline_spec_id: 's1',
        pipeline_name: 'Churn recipe',
        data_source_id: 'ds1',
        mode,
        rows: mode === 'combined' ? 1290 : 300,
        rows_new: 300,
        rows_original: 1000,
        duplicates_removed: 10,
        rows_combined: 1290,
        target: 'y',
        promotes_automatically: false,
        run_id: confirm ? 'r9' : undefined,
      }),
    );
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Retrain with this data' }));
    expect(await screen.findByText(/Churn recipe/)).toBeInTheDocument();
    expect(retrain).toHaveBeenCalledTimes(1);
    expect(retrain).toHaveBeenLastCalledWith('b1', false, 'combined');
    const counts = screen.getByTestId('backtest-retrain-counts').textContent ?? '';
    expect(counts).toMatch(/1,000 original rows \+ 290 new rows \(10 exact duplicates left out\) = 1,290/);
    await userEvent.click(screen.getByLabelText('Only the new data'));
    await waitFor(() => expect(retrain).toHaveBeenLastCalledWith('b1', false, 'new_only'));
    expect(await screen.findByText(/Only the 300 new rows/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Start the run' }));
    await waitFor(() => expect(retrain).toHaveBeenLastCalledWith('b1', true, 'new_only'));
  });

  it('does not offer to start or retrain to a read-only user', async () => {
    list.mockResolvedValue([job()]);
    get.mockResolvedValue(job());
    setup(false);
    expect(await screen.findByText(/worse: consider retraining/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Check the model' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Retrain with this data' })).toBeNull();
  });
});

describe('pre-flight', () => {
  it('shows the coded problems before the check starts and blocks it', async () => {
    preflight.mockResolvedValue({
      ...PRE,
      ok: false,
      errors: [{ code: 'backtest_target_missing', params: { target: 'y' } }],
    });
    setup();
    await screen.findByRole('option', { name: 'Fresh data' });
    await userEvent.selectOptions(screen.getByLabelText('New data'), 'ds1');
    const box = await screen.findByTestId('backtest-preflight');
    await waitFor(() => expect(box.textContent).toMatch(/no column named "y"/));
    expect(screen.getByRole('button', { name: 'Check the model' })).toBeDisabled();
  });

  it('shows the row count and the small-file warning but still allows the check', async () => {
    preflight.mockResolvedValue({
      ...PRE,
      rows: 12,
      rows_labelled: 12,
      small: true,
      warnings: [{ code: 'small_file', params: { rows: 12, needed: 30 } }],
    });
    setup();
    await screen.findByRole('option', { name: 'Fresh data' });
    await userEvent.selectOptions(screen.getByLabelText('New data'), 'ds1');
    const box = await screen.findByTestId('backtest-preflight');
    await waitFor(() => expect(box.textContent).toMatch(/12 rows, 12 with a usable outcome/));
    expect(box.textContent).toMatch(/at least 30/);
    expect(screen.getByRole('button', { name: 'Check the model' })).toBeEnabled();
  });
});

describe('backtest helpers', () => {
  it('keys, fractions, retrain gate and warning params', () => {
    expect(targetKey(TARGET)).toBe('trial:r1:t1');
    expect(targetKey({ kind: 'deployment', deploymentId: 'd' })).toBe('deployment:d');
    expect(isFraction('AUC')).toBe(true);
    expect(isFraction('RMSE')).toBe(false);
    expect(canRetrain(job())).toBe(true);
    expect(canRetrain(job({ retrain: { run_id: 'x', started_at: '' } }))).toBe(false);
    expect(canRetrain(undefined)).toBe(false);
    expect(warningParams({ columns: ['a', 'b'], count: 2 })).toEqual({ columns: 'a, b', count: 2 });
  });
});
