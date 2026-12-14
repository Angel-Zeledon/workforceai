import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BacktestResult, BacktestSeries } from '@/api/forecastLab';
import { forecastLabApi } from '@/api/forecastLab';
import { buildFigure, ForecastBacktestPanel } from './ForecastBacktestPanel';

vi.mock('@/api/forecastLab', () => ({ forecastLabApi: { backtest: vi.fn() } }));
vi.mock('@/components/PlotlyFigure', () => ({
  PlotlyFigure: ({ figure }: { figure: { data: unknown[] } }) => (
    <div data-testid="figure">{figure.data.length} traces</div>
  ),
}));

const series = (over: Partial<BacktestSeries> = {}): BacktestSeries => ({
  history: { dates: ['2024-01-01', '2024-02-01'], values: [1, 2] },
  windows_detail: [
    {
      index: 1,
      start: '2024-03-01',
      end: '2024-04-01',
      mae: 2.5,
      mape: 10,
      bias: -0.5,
      coverage: 0.5,
      dates: ['2024-03-01', '2024-04-01'],
      actual: [3, 4],
      forecast: [3, 3],
      lower: [2, 2],
      upper: [4, 4],
    },
  ],
  summary: { mae: 2.5, mape: 10, bias: -0.5, coverage: 0.5 },
  future: {
    available: true,
    dates: ['2024-05-01'],
    forecast: [5],
    lower: [4],
    upper: [6],
  },
  ...over,
});

const single = (over: Partial<BacktestSeries> = {}): BacktestResult => ({
  mode: 'single',
  fh: 2,
  windows: 3,
  coverage_target: 0.9,
  interval_method: 'empirical',
  seasonal_period: null,
  target: 'y',
  ...series(over),
});

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ForecastBacktestPanel runId="r1" trialId="t1" />
    </QueryClientProvider>,
  );
}

describe('ForecastBacktestPanel', () => {
  beforeEach(() => vi.clearAllMocks());

  it('runs with the chosen windows and level, then shows table, chart and method', async () => {
    vi.mocked(forecastLabApi.backtest).mockResolvedValue(single());
    renderPanel();
    await userEvent.selectOptions(screen.getByLabelText(/^past windows/i), '5');
    await userEvent.selectOptions(screen.getByLabelText(/^band level/i), '0.95');
    await userEvent.click(screen.getByRole('button', { name: /run backtest/i }));
    await waitFor(() => expect(screen.getByTestId('backtest-result')).toBeInTheDocument());
    expect(forecastLabApi.backtest).toHaveBeenCalledWith('r1', 't1', { windows: 5, coverage: 0.95 });
    expect(screen.getByTestId('figure')).toHaveTextContent('7 traces');
    expect(screen.getByRole('table')).toHaveTextContent('2024-03-01 to 2024-04-01');
    expect(screen.getByText(/built from its past errors/i)).toBeInTheDocument();
  });

  it('says why there is no future forecast', async () => {
    vi.mocked(forecastLabApi.backtest).mockResolvedValue(
      single({ future: { available: false, reason_code: 'future_needs_covariates' } }),
    );
    renderPanel();
    await userEvent.click(screen.getByRole('button', { name: /run backtest/i }));
    expect(await screen.findByTestId('backtest-no-future')).toHaveTextContent(/extra columns/i);
  });

  it('shows the bottom-up note for many series', async () => {
    vi.mocked(forecastLabApi.backtest).mockResolvedValue({
      mode: 'panel',
      fh: 2,
      windows: 3,
      coverage_target: 0.9,
      interval_method: 'model',
      seasonal_period: null,
      target: 'y',
      summary: series().summary,
      skipped: [],
      series: [
        { series: 'A', ...series() },
        { series: 'B', ...series() },
      ],
      hierarchy: {
        series_used: ['A', 'B'],
        share_of_total_pct: 80,
        note_code: 'bottom_up_sum',
        windows: [],
        sum_of_series: 110,
        total_actual: 100,
        gap_pct: 10,
      },
    });
    renderPanel();
    await userEvent.click(screen.getByRole('button', { name: /run backtest/i }));
    const note = await screen.findByTestId('backtest-hierarchy');
    expect(note).toHaveTextContent(/bottom-up/i);
    expect(note).toHaveTextContent(/10% above/);
    expect(screen.getByLabelText(/^series$/i)).toBeInTheDocument();
  });

  it('shows an error when the call fails', async () => {
    vi.mocked(forecastLabApi.backtest).mockRejectedValue(new Error('boom'));
    renderPanel();
    await userEvent.click(screen.getByRole('button', { name: /run backtest/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not be run/i);
  });
});

describe('buildFigure', () => {
  it('leaves the future out when it is unavailable', () => {
    const fig = buildFigure(series({ future: { available: false } }), {
      actual: 'a',
      backtest: (n) => `b${n}`,
      future: 'f',
      band: 'band',
    });
    expect(fig.data.some((d) => d.name === 'f')).toBe(false);
  });
});
