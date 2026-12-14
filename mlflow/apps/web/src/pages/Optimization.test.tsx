import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  hpoApi: {
    options: vi.fn(),
    defaults: vi.fn(),
    list: vi.fn(),
    create: vi.fn(),
    get: vi.fn(),
    trials: vi.fn(),
    analysis: vi.fn(),
    cancel: vi.fn(),
    resume: vi.fn(),
    remove: vi.fn(),
    trainBest: vi.fn(),
  },
}));
vi.mock('react-plotly.js', () => ({ default: () => <div data-testid="plot" /> }));
class FakeResizeObserver {
  observe() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', FakeResizeObserver);
const access = vi.hoisted(() => ({ value: { isAdmin: true, isLoading: false, canWrite: true } }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => access.value }));

import { hpoApi } from '@/api/endpoints';
import { Optimization } from '@/pages/Optimization';
import { ImportanceBars, OptimizationStudy } from '@/pages/OptimizationStudy';

const counts = { running: 0, complete: 3, pruned: 1, fail: 0, total: 4 };
const study = {
  id: 's1',
  project_id: 'p1',
  name: 'rf search',
  kind: 'model',
  status: 'completed',
  stop_reason: 'max_trials',
  error_code: null,
  error_detail: null,
  source_run_id: 'r1',
  source_trial_id: 't1',
  model_id: 'rf',
  counts,
  objectives: [{ metric: 'AUC', direction: 'maximize' }],
  best: { number: 2, value: 0.93, params: { n_estimators: 120 } },
  pareto_size: null,
  spec: { budget: { max_trials: 4, parallelism: 1 } },
  created_at: '2026-12-01T10:00:00Z',
};
const options = {
  samplers: [
    { name: 'random', available: true, multi_objective: true },
    { name: 'tpe', available: true, multi_objective: true },
    { name: 'cmaes', available: false, multi_objective: false },
  ],
  pruners: ['median', 'asha'],
  metrics: [{ metric: 'AUC', direction: 'maximize' }],
  measured_metrics: ['latency_ms'],
  limits: { max_trials: 50, parallelism: 2, timeout_s: 3600, folds: { default: 5, min: 2, max: 10 } },
  defaults: { max_trials: 20, parallelism: 1 },
};

function setup(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/optimization" element={<Optimization />} />
          <Route path="/workspaces/:wsId/projects/:projectId/optimization/:studyId" element={<OptimizationStudy />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  access.value = { isAdmin: true, isLoading: false, canWrite: true };
  vi.mocked(hpoApi.options).mockResolvedValue(options as never);
});

describe('Optimization list', () => {
  it('lists studies with status and best value', async () => {
    vi.mocked(hpoApi.list).mockResolvedValue([study] as never);
    setup('/workspaces/w1/projects/p1/optimization');
    expect(await screen.findByText('rf search')).toBeInTheDocument();
    expect(screen.getByText('Finished')).toBeInTheDocument();
    expect(screen.getByText('0.93')).toBeInTheDocument();
  });

  it('opens the form from a model link and sends the edited space', async () => {
    vi.mocked(hpoApi.list).mockResolvedValue([]);
    vi.mocked(hpoApi.defaults).mockResolvedValue({
      task: 'classification',
      model_id: 'rf',
      supported: true,
      space: [{ name: 'n_estimators', type: 'int', low: 10, high: 300 }],
      objectives: [{ metric: 'AUC', direction: 'maximize' }],
      sampler: 'tpe',
      folds: 5,
      max_trials: 20,
    });
    vi.mocked(hpoApi.create).mockResolvedValue({ ...study, id: 's9' } as never);
    setup('/workspaces/w1/projects/p1/optimization?run=r1&trial=t1');
    await userEvent.click(await screen.findByRole('button', { name: 'Start study' }));
    await waitFor(() => expect(hpoApi.create).toHaveBeenCalled());
    const [project, body] = vi.mocked(hpoApi.create).mock.calls[0]!;
    expect(project).toBe('p1');
    expect(body.source_trial_id).toBe('t1');
    expect(body.spec.space?.[0]?.name).toBe('n_estimators');
    expect(body.spec.sampler).toEqual({ name: 'tpe' });
    expect(body.spec.budget?.max_trials).toBe(20);
  });

  it('hides the new study button without write access', async () => {
    access.value = { isAdmin: false, isLoading: false, canWrite: false };
    vi.mocked(hpoApi.list).mockResolvedValue([]);
    setup('/workspaces/w1/projects/p1/optimization');
    expect(await screen.findByText(/No studies yet/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New study' })).toBeNull();
  });
});

describe('OptimizationStudy', () => {
  it('shows the best settings, importance and trials; trains the best', async () => {
    vi.mocked(hpoApi.get).mockResolvedValue(study as never);
    vi.mocked(hpoApi.trials).mockResolvedValue([
      { id: 'a', study_id: 's1', number: 0, state: 'complete', params: { n_estimators: 50 }, values: [0.9], metrics: {}, intermediate: {}, feasible: true, error: null },
      { id: 'b', study_id: 's1', number: 1, state: 'pruned', params: { n_estimators: 20 }, values: null, metrics: {}, intermediate: {}, feasible: true, error: null },
    ] as never);
    vi.mocked(hpoApi.analysis).mockResolvedValue({
      history: [{ number: 0, value: 0.9, best_so_far: 0.9, state: 'complete' }],
      importance: { n_estimators: 0.8 },
      parallel: { params: [], rows: [] },
      curves: [],
      best: [],
      counts,
    });
    vi.mocked(hpoApi.trainBest).mockResolvedValue({});
    setup('/workspaces/w1/projects/p1/optimization/s1');
    expect(await screen.findByText('120')).toBeInTheDocument();
    expect(await screen.findByText('Stopped early')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Train best settings' }));
    await waitFor(() => expect(hpoApi.trainBest).toHaveBeenCalledWith('s1'));
    expect(await screen.findByText(/Training of the best settings started/)).toBeInTheDocument();
  });

  it('resumes with more trials added to the total', async () => {
    vi.mocked(hpoApi.get).mockResolvedValue(study as never);
    vi.mocked(hpoApi.trials).mockResolvedValue([]);
    vi.mocked(hpoApi.analysis).mockResolvedValue({
      history: [],
      importance: {},
      parallel: { params: [], rows: [] },
      curves: [],
      best: [],
      counts,
    });
    vi.mocked(hpoApi.resume).mockResolvedValue(study as never);
    setup('/workspaces/w1/projects/p1/optimization/s1');
    await userEvent.click(await screen.findByRole('button', { name: 'Run more' }));
    await waitFor(() => expect(hpoApi.resume).toHaveBeenCalledWith('s1', 14));
  });

  it('draws the parallel coordinates, learning curves and Pareto front when the study has them', async () => {
    const multi = { ...study, objectives: [{ metric: 'AUC', direction: 'maximize' }, { metric: 'latency_ms', direction: 'minimize' }], best: null, pareto_size: 1 };
    vi.mocked(hpoApi.get).mockResolvedValue(multi as never);
    const rows = [
      { id: 'a', study_id: 's1', number: 0, state: 'complete', params: { n_estimators: 50 }, values: [0.9, 12], metrics: {}, intermediate: {}, feasible: true, error: null },
      { id: 'b', study_id: 's1', number: 1, state: 'complete', params: { n_estimators: 90 }, values: [0.8, 30], metrics: {}, intermediate: {}, feasible: true, error: null },
    ];
    vi.mocked(hpoApi.trials).mockResolvedValue(rows as never);
    vi.mocked(hpoApi.analysis).mockResolvedValue({
      history: [{ number: 0, value: 0.9, best_so_far: 0.9, state: 'complete' }],
      importance: {},
      parallel: {
        params: ['n_estimators'],
        rows: [
          { number: 0, params: { n_estimators: 50 }, value: 0.9, state: 'complete' },
          { number: 1, params: { n_estimators: 90 }, value: 0.8, state: 'complete' },
        ],
      },
      curves: [{ number: 0, state: 'complete', steps: { '0': 0.8, '1': 0.9 } }],
      best: [rows[0]],
      counts,
    } as never);
    setup('/workspaces/w1/projects/p1/optimization/s1');
    expect(await screen.findByTestId('parallel-plot')).toBeInTheDocument();
    expect(screen.getByText('Learning curves')).toBeInTheDocument();
    expect(screen.getByRole('figure', { name: 'Best trade-offs' })).toBeInTheDocument();
  });

  it('importance bars say when there is nothing to show', () => {
    render(<ImportanceBars importance={{}} />);
    expect(screen.getByText('Needs more finished trials.')).toBeInTheDocument();
  });
});
