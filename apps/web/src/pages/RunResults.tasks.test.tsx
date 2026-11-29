import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('react-plotly.js', () => ({
  default: (props: { data: unknown[] }) => (
    <div data-testid="plotly">{JSON.stringify(props.data)}</div>
  ),
}));

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: vi.fn(),
    trials: vi.fn(),
    trialDownload: vi.fn(),
    trialPlot: vi.fn(),
    ensembleOptions: vi.fn(),
    createEnsemble: vi.fn(),
  },
  experimentsApi: { get: vi.fn() },
  describeApi: { models: vi.fn(), metrics: vi.fn() },
  pipelineSpecsApi: { get: vi.fn() },
  pipelinesApi: { list: () => Promise.resolve([]) },
  workspacesApi: { get: () => Promise.resolve({ id: 'w1', name: 'WS' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p1', name: 'Proj', tags: [] }) },
  projectMembersApi: { access: () => Promise.resolve({ can_edit: true, can_manage: true }) },
}));
// Run-page children with their own tests.
vi.mock('@/components/RunExplainerCard', () => ({ RunExplainerCard: () => null }));
vi.mock('@/components/EventLogDrawer', () => ({ EventLogDrawer: () => null }));

import { describeApi, experimentsApi, pipelineSpecsApi, runsApi } from '@/api/endpoints';
import { RunDetail } from './RunDetail';

const trial = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1',
  model_id: id,
  name: id,
  rank: null,
  metrics: {},
  is_best: false,
  status: 'succeeded',
  duration_ms: 1500,
  error: null,
  has_artifact: true,
  size_bytes: 2048,
  kind: 'compare',
  ...over,
});

function setup(task: string, snapshot: Record<string, unknown>, items: unknown[]) {
  vi.mocked(runsApi.get).mockResolvedValue({
    id: 'r1',
    experiment_id: 'e1',
    project_id: 'p1',
    workspace_id: 'w1',
    status: 'succeeded',
    started_at: null,
    finished_at: null,
    snapshot: { task, ...snapshot },
    pipeline_spec_id: 'spec1',
  } as never);
  vi.mocked(runsApi.trials).mockResolvedValue({ run_id: 'r1', items } as never);
  vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
    supported: false,
    reason: 'Blend and stack are available for classification and regression runs.',
    task,
    min_members: 2,
    max_members: 10,
    blend_methods: [],
    meta_learners: [],
    trials: [],
  } as never);
  vi.mocked(experimentsApi.get).mockResolvedValue({ name: 'Exp', task, target: null } as never);
  vi.mocked(describeApi.models).mockResolvedValue([]);
  vi.mocked(describeApi.metrics).mockResolvedValue([]);
  vi.mocked(pipelineSpecsApi.get).mockResolvedValue({ model_selection: { mode: 'compare' } } as never);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/runs/r1']}>
        <Routes>
          <Route path="/runs/:runId" element={<RunDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// jsdom has no ResizeObserver; PlotlyFigure sizes itself with one.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

describe('Run page Leaderboard for anomaly and time-series runs', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows the anomaly-score distribution from the API for the picked detector', async () => {
    vi.mocked(runsApi.trialPlot).mockImplementation((_run, trialId) =>
      Promise.resolve({
        kind: 'score_distribution',
        task: 'anomaly',
        generated_at: '',
        figure: { data: [{ type: 'histogram', x: [trialId === 'iforest' ? 0.11 : 0.77] }], layout: {} },
      } as never),
    );
    setup('anomaly', {}, [trial('iforest'), trial('knn'), trial('lof', { status: 'failed', has_artifact: false })]);

    expect(await screen.findByText('Anomaly score distribution')).toBeInTheDocument();
    expect(await screen.findByTestId('plotly')).toHaveTextContent('0.11');
    expect(runsApi.trialPlot).toHaveBeenCalledWith('r1', 'iforest', 'score_distribution');
    // No "best model" for detectors without a ranking metric.
    expect(screen.queryByText('Best model')).not.toBeInTheDocument();
    // ...no trophy, and one line says why nothing is ranked.
    expect(screen.queryByRole('img', { name: /best model/i })).not.toBeInTheDocument();
    expect(
      screen.getByText('These models have no score to rank them, so none is better than the others.'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/ranked by the engine/i)).not.toBeInTheDocument();

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Detector' }), 'knn');
    await waitFor(() => expect(screen.getByTestId('plotly')).toHaveTextContent('0.77'));
    // Failed detectors are not offered.
    expect(screen.queryByRole('option', { name: 'lof' })).not.toBeInTheDocument();
    // Ensembles stay off with the server's short reason.
    expect(
      screen.getByText('Blend and stack are available for classification and regression runs.'),
    ).toBeInTheDocument();
  });

  it('says when the scores are a sample and shows the API reason on failure', async () => {
    vi.mocked(runsApi.trialPlot).mockImplementation((_run, trialId) =>
      trialId === 'iforest'
        ? Promise.resolve({
            kind: 'score_distribution',
            task: 'anomaly',
            generated_at: '',
            rows_scored: 20000,
            rows_total: 50000,
            figure: { data: [{ type: 'histogram', x: [0.1] }], layout: {} },
          } as never)
        : Promise.reject(
            Object.assign(new Error('Request failed with status code 404'), {
              isAxiosError: true,
              response: { status: 404, data: { detail: 'Inline-data runs cannot be re-scored.' } },
            }),
          ),
    );
    setup('anomaly', {}, [trial('iforest'), trial('knn')]);
    expect(
      // The run page loads a few queries first; allow a slow CI box.
      await screen.findByText(/random sample of 20,000 of 50,000 rows/, undefined, { timeout: 5000 }),
    ).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Detector' }), 'knn');
    expect(await screen.findByText(/Inline-data runs cannot be re-scored/)).toBeInTheDocument();
  });

  it('says when a forecast used the row order because there was no date column', async () => {
    setup('time_series', { setup_params: { fh: 3, fold: 2, _time_index: 'row_order' } }, [
      trial('naive', { metrics: { MASE: 2.5 } }),
    ]);
    expect(await screen.findByTestId('no-date-notice')).toHaveTextContent(
      'No date column: rows are treated as already in time order.',
    );
  });

  it('ranks forecasters by MASE (lower is better) and shows the forecast settings', async () => {
    setup('time_series', { setup_params: { fh: 6, fold: 2, fold_strategy: 'sliding' } }, [
      trial('naive', { metrics: { MASE: 2.5, MAE: 10 } }),
      trial('theta', { metrics: { MASE: 1.2, MAE: 12 } }),
    ]);
    expect(await screen.findByText(/horizon 6 · 2 sliding folds/)).toBeInTheDocument();
    expect(screen.queryByTestId('no-date-notice')).not.toBeInTheDocument();
    expect(screen.getByText(/ranked by MASE/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'theta' })).toBeInTheDocument();
    expect(runsApi.trialPlot).not.toHaveBeenCalled();
  });
});
