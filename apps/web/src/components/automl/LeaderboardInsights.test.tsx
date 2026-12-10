import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { automlApi, type CompareResult, type InsightRow, type Insights, type SearchLog } from '@/api/automl';
import { LeaderboardInsights } from './LeaderboardInsights';

vi.mock('@/api/automl', () => ({
  automlApi: { insights: vi.fn(), log: vi.fn(), compare: vi.fn() },
}));
vi.mock('@/components/PlotlyFigure', () => ({
  PlotlyFigure: ({ figure }: { figure: { data: unknown[] } }) => <div data-testid="figure">{figure.data.length}</div>,
}));

const row = (id: string, over: Partial<InsightRow> = {}): InsightRow => ({
  trial_id: id,
  name: `Model ${id}`,
  model_id: id,
  kind: null,
  position: 1,
  stage: 1,
  sample: null,
  full_data: true,
  cv: 0.9,
  holdout: 0.88,
  train_ms: 1500,
  latency_ms_1k: 12,
  latency_ms_row: 0.1,
  size_bytes: 20_000,
  overfit: false,
  warnings: false,
  promoted: false,
  frontier_latency: true,
  frontier_train: false,
  metrics: {},
  ...over,
});

const insights = (): Insights => ({
  run_id: 'r1',
  task: 'classification',
  metric: 'F1',
  higher_is_better: true,
  metrics: ['F1', 'Accuracy'],
  rows: [row('a'), row('b', { cv: 0.85, frontier_latency: false, overfit: true }), row('c', { full_data: false, sample: 0.32 })],
  baseline: null,
  recommendations: [
    { kind: 'most_accurate', trial_id: 'a', reason: 'best_score', params: { score: 0.9 } },
    { kind: 'fast_accurate', trial_id: 'c', reason: 'same_accuracy_faster', params: { gap_pct: 0.5, speedup: 3 } },
    { kind: 'deployment', trial_id: 'b', reason: 'no_clean_candidate', params: { score: 0.85 } },
  ],
  mode: 'autopilot',
});

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <LeaderboardInsights runId="r1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('LeaderboardInsights', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(automlApi.insights).mockResolvedValue(insights());
  });

  it('shows the three recommendations with their reasons', async () => {
    renderIt();
    const best = await screen.findByTestId('rec-most_accurate');
    expect(best).toHaveTextContent(/most accurate/i);
    expect(best).toHaveTextContent('Model a');
    expect(screen.getByTestId('rec-fast_accurate')).toHaveTextContent(/3 times faster/i);
    expect(screen.getByTestId('rec-deployment')).toHaveTextContent(/check its notes/i);
  });

  it('lists every model with notes and draws the frontier', async () => {
    renderIt();
    await screen.findByTestId('rec-most_accurate');
    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('row')).toHaveLength(4);
    expect(table).toHaveTextContent(/much better on training data/i);
    expect(table).toHaveTextContent(/32% of the rows/i);
    expect(screen.getByTestId('figure')).toBeInTheDocument();
  });

  it('asks again for another metric', async () => {
    renderIt();
    await screen.findByTestId('rec-most_accurate');
    await userEvent.selectOptions(screen.getByLabelText(/^metric$/i), 'Accuracy');
    expect(automlApi.insights).toHaveBeenLastCalledWith('r1', 'Accuracy');
  });

  it('compares picked models', async () => {
    const result: CompareResult = {
      metrics: ['F1'],
      higher_is_better: { F1: true },
      trials: [
        { trial_id: 'a', name: 'Model a', model_id: 'a', status: 'succeeded', metrics: { F1: 0.9 }, diff_to_first: { F1: 0 }, train_ms: 1000, latency_ms_1k: 5, size_bytes: 100, overfit: false },
        { trial_id: 'b', name: 'Model b', model_id: 'b', status: 'succeeded', metrics: { F1: 0.85 }, diff_to_first: { F1: -0.05 }, train_ms: 900, latency_ms_1k: 7, size_bytes: 200, overfit: true },
      ],
    };
    vi.mocked(automlApi.compare).mockResolvedValue(result);
    renderIt();
    await screen.findByTestId('rec-most_accurate');
    const open = screen.getByRole('button', { name: /compare \(0\)/i });
    expect(open).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox', { name: /pick model a/i }));
    await userEvent.click(screen.getByRole('checkbox', { name: /pick model b/i }));
    await userEvent.click(screen.getByRole('button', { name: /compare \(2\)/i }));
    const t = await screen.findByTestId('compare-table');
    expect(automlApi.compare).toHaveBeenCalledWith('r1', ['a', 'b']);
    expect(t).toHaveTextContent('-0.05');
  });

  it('loads the search log only when opened', async () => {
    const log: SearchLog = {
      run_id: 'r1',
      status: 'succeeded',
      settings: { mode: 'autopilot', stages: 2, max_models: 30, max_minutes: 20, early_stopping: null, sample: 0.32, capped_by_account: { max_models: 30 } },
      metric: 'F1',
      entries: [
        { trial_id: 'a', name: 'Model a', model_id: 'a', stage: 1, status: 'succeeded', is_baseline: false, sample: 0.32, rows: 1000, score: 0.8, duration_ms: 500, decision: 'advanced', parent: null, rank: 1 },
        { trial_id: null, name: 'svm', model_id: 'svm', stage: 1, status: 'not_started', is_baseline: false, sample: null, rows: null, score: null, duration_ms: null, decision: 'skipped_models', parent: null, rank: null },
      ],
      counts: {},
      budget_used_minutes: 1.5,
    };
    vi.mocked(automlApi.log).mockResolvedValue(log);
    renderIt();
    await screen.findByTestId('rec-most_accurate');
    expect(automlApi.log).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /^show$/i }));
    const panel = await screen.findByTestId('search-log');
    expect(panel).toHaveTextContent(/moved on to stage 2/i);
    expect(panel).toHaveTextContent(/model limit reached/i);
    expect(screen.getByTestId('log-capped')).toHaveTextContent(/30 models/);
  });

  it('renders nothing when there are no models', async () => {
    vi.mocked(automlApi.insights).mockResolvedValue({ ...insights(), rows: [], recommendations: [] });
    const { container } = renderIt();
    await vi.waitFor(() => expect(automlApi.insights).toHaveBeenCalled());
    await vi.waitFor(() => expect(container.querySelector('[data-testid="automl-insights"]')).toBeNull());
  });
});
