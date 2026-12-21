/**
 * No-raw-literal coverage for the run / results pages (group C, ns `runs`).
 * Components have their own file: src/components/runs.i18n.test.tsx.
 * Child components owned by other groups are mocked out.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement, ReactNode } from 'react';
import { i18n, setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  trials: vi.fn(),
  trial: vi.fn(),
  trialPlot: vi.fn(),
  ensembleOptions: vi.fn(),
  experiment: vi.fn(),
  models: vi.fn(),
  metrics: vi.fn(),
  spec: vi.fn(),
  plotForRun: vi.fn(),
  plotRegistry: vi.fn(),
  pipelines: vi.fn(),
  access: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: api.get,
    trials: api.trials,
    trial: api.trial,
    trialPlot: api.trialPlot,
    ensembleOptions: api.ensembleOptions,
    cancel: vi.fn(),
    promote: vi.fn(),
    trialDownload: vi.fn(),
    createEnsemble: vi.fn(),
  },
  experimentsApi: { get: api.experiment },
  describeApi: { models: api.models, metrics: api.metrics },
  pipelineSpecsApi: { get: api.spec },
  plotsApi: { forRun: api.plotForRun, registry: api.plotRegistry },
  pipelinesApi: { list: api.pipelines },
  projectMembersApi: { access: api.access },
  workspacesApi: { get: () => Promise.resolve({ id: 'w1', name: 'Studio demo' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p1', name: 'Juice demo', tags: [] }) },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));
// Owned by other groups (or covered by the component test file).
vi.mock('@/components/WorkerLoadCard', () => ({ WorkerLoadCard: () => null }));
vi.mock('@/components/CommentsPanel', () => ({ CommentsPanel: () => null }));
vi.mock('@/components/DeployFromPipelineDialog', () => ({ DeployFromPipelineDialog: () => null }));
vi.mock('@/components/deploy/DeployExportPanel', () => ({ DeployExportPanel: () => null }));
vi.mock('@/components/PipelineDiagram', () => ({ PipelineDiagram: () => null }));
vi.mock('@/components/TrainingChart', () => ({ TrainingChart: () => null }));
vi.mock('@/components/EventLogDrawer', () => ({ EventLogDrawer: () => null }));
vi.mock('@/components/RunExplainerCard', () => ({ RunExplainerCard: () => null }));
vi.mock('@/components/RunReproCard', () => ({ RunReproCard: () => null })); // ask their own APIs
vi.mock('@/components/automl/LeaderboardInsights', () => ({ LeaderboardInsights: () => null }));

import { RunPage } from './RunDetail';
import { ModelCard } from './ModelCard';

function at(path: string, route: string, element: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  }
  return renderPseudo(
    <Routes>
      <Route path={route} element={element} />
    </Routes>,
    { wrapper: Wrapper },
  );
}

const RUN = {
  id: 'r1',
  experiment_id: 'e1',
  project_id: 'p1',
  workspace_id: 'w1',
  status: 'succeeded',
  started_at: '2026-11-01T10:00:00Z',
  finished_at: '2026-11-01T10:05:00Z',
  created_at: '2026-11-01T10:00:00Z',
  duration_ms: 300_000,
  error: null,
  snapshot: { task: 'regression', fold: 5 },
  pipeline_spec_id: 'spec1',
  leaderboard: [{ Model: 'Ridge', RMSE: 1.25, R2: 0.9 }],
};

const trialRow = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1',
  model_id: id,
  name: id,
  rank: null,
  metrics: { RMSE: 1.5 },
  is_best: false,
  status: 'succeeded',
  duration_ms: 1500,
  error: null,
  has_artifact: true,
  size_bytes: 2048,
  kind: 'compare',
  ...over,
});

/** Durations, sizes and dates rendered by the shared formatters. */
/** Names the registry breadcrumb loads (workspace, project). */
const TRAIL = ['Studio demo', 'Juice demo'];
const FORMATTED = [...TRAIL, /\d[\d.,]*\s?(ms|s|B|KB|MB)/, /\d+m \d+s/, /[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M/];

class FakeResizeObserver {
  observe() {}
  disconnect() {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', FakeResizeObserver);
  api.get.mockResolvedValue(RUN);
  api.access.mockResolvedValue({ can_edit: true, can_manage: true });
  api.experiment.mockResolvedValue({ name: 'House prices', task: 'regression', target: 'price' });
  api.models.mockResolvedValue([]);
  api.metrics.mockResolvedValue([]);
  api.spec.mockResolvedValue({ name: 'House prices', model_selection: { mode: 'compare', sort: 'RMSE' } });
  api.pipelines.mockResolvedValue([]);
  api.ensembleOptions.mockResolvedValue({
    supported: true,
    reason: null,
    task: 'regression',
    min_members: 2,
    max_members: 10,
    blend_methods: [],
    meta_learners: [],
    trials: [
      { id: 'ridge', eligible: true, reason: null },
      { id: 'lasso', eligible: true, reason: null },
      { id: 'broken', eligible: false, reason: 'Failed trials cannot be combined.' },
    ],
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('no raw literals: run pages', () => {
  it('run page header, leaderboard (with promoted versions) and log tabs', async () => {
    api.trials.mockResolvedValue({ run_id: 'r1', items: [] });
    at('/runs/r1', '/runs/:runId', <RunPage />);
    await screen.findByText(pseudo('succeeded'));
    await screen.findByText(/No trial from this run has been promoted yet/);
    expectNoRawLiterals(document.body, { allow: ['r1', 'House prices', ...FORMATTED] });
    await userEvent.click(screen.getByRole('tab', { name: pseudo('Training') }));
    await screen.findByText(pseudo('Frozen copy of every parameter the engine received when this run was submitted. Use it to reproduce the result.'));
    expectNoRawLiterals(document.body, {
      allow: ['r1', 'House prices', 'price ·', /[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M ·/, 'task', 'regression', 'fold', '5', ...FORMATTED],
    });
  });

  it('run results with a best model, a failed trial and ensemble picks', async () => {
    api.trials.mockResolvedValue({
      run_id: 'r1',
      items: [
        trialRow('ridge', { metrics: { RMSE: 3.2 } }),
        trialRow('lasso', { metrics: { RMSE: 1.1 } }),
        trialRow('broken', {
          status: 'failed',
          error: 'ValueError: boom',
          has_artifact: false,
          size_bytes: null,
          duration_ms: null,
          metrics: {},
        }),
      ],
    });
    at('/runs/r1', '/runs/:runId', <RunPage />);
    await screen.findByText(pseudo('Best model'));
    await screen.findByText(pseudo('Select models to download them together, or 2 to 10 to blend or stack them into a new model.'));
    await userEvent.click(screen.getByRole('button', { name: pseudo('Show error') }));
    await screen.findByText(/ValueError: boom/);
    expectNoRawLiterals(document.body, {
      allow: [
        'House prices',
        'ridge',
        'lasso',
        'broken',
        'RMSE',
        'ValueError: boom',
        'Failed trials cannot be combined.',
        ...FORMATTED,
      ],
    });
  });

  it('run results while training is in progress', async () => {
    api.get.mockResolvedValue({ ...RUN, status: 'running', finished_at: null });
    api.trials.mockResolvedValue({ run_id: 'r1', items: [trialRow('ridge', { status: 'running', metrics: {} })] });
    at('/runs/r1?tab=leaderboard', '/runs/:runId', <RunPage />);
    await screen.findByText(pseudo('Training is still in progress.'));
    expectNoRawLiterals(document.body, { allow: ['House prices', 'ridge', ...FORMATTED] });
  });

  it('trial compare, metrics tab', async () => {
    api.trial.mockImplementation((_run: string, id: string) =>
      Promise.resolve({
        id,
        model_id: id === 'a' ? 'ridge' : 'lasso',
        task: 'regression',
        rank: id === 'a' ? 1 : 2,
        is_best: id === 'a',
        metrics: { RMSE: id === 'a' ? 1.1 : 1.3 },
        pipeline_tree: null,
      }),
    );
    api.trialPlot.mockResolvedValue({ figure: { data: [], layout: {} } });
    api.trials.mockResolvedValue({ run_id: 'r1', items: [trialRow('a'), trialRow('b')] });
    at('/runs/r1?tab=compare&a=a&b=b', '/runs/:runId', <RunPage />);
    await screen.findByText(pseudo('Rank #1 · Best'));
    const allow = ['ridge', 'lasso', 'a', 'b', 'RMSE', 'r1', 'House prices', ...FORMATTED];
    expectNoRawLiterals(document.body, { allow });
    await userEvent.click(screen.getByRole('radio', { name: pseudo('Diagnostics') }));
    expect(await screen.findAllByTestId('plotly-figure')).toHaveLength(4);
    expectNoRawLiterals(document.body, { allow });
  });

  it('trial compare with fewer than two trained models', async () => {
    api.trials.mockResolvedValue({ run_id: 'r1', items: [trialRow('a')] });
    at('/runs/r1?tab=compare', '/runs/:runId', <RunPage />);
    await screen.findByText(pseudo('Compare needs two trained models in this run.'));
    expectNoRawLiterals(document.body, { allow: ['r1', 'House prices', ...FORMATTED] });
  });

  it('model card with plots, and its not-promoted state with the promote dialog', async () => {
    api.plotRegistry.mockResolvedValue({ tasks: { regression: ['prediction_error', 'residuals', 'learning_curve'] } });
    api.plotForRun.mockResolvedValue({ figure: { data: [], layout: {} } });
    const { unmount } = at('/runs/r1/model-card', '/runs/:runId/model-card', <ModelCard />);
    await screen.findByText(pseudo('Predicted vs. actual'));
    expectNoRawLiterals(document.body, { allow: ['RMSE', 'R2', 'Studio demo', 'Juice demo', /[\d.,]+/] });
    unmount();
    api.plotForRun.mockRejectedValue({
      response: { status: 404, data: { detail: 'x', code: 'no_saved_pipeline_for_this_run_call', params: {} } },
    });
    at('/runs/r1/model-card', '/runs/:runId/model-card', <ModelCard />);
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Promote this run') }));
    await screen.findByText(pseudo('Promote run'));
    expectNoRawLiterals(document.body, { allow: ['RMSE', 'R2', 'Studio demo', 'Juice demo', /[\d.,]+/] });
  });

  it('forecast workbench', async () => {
    api.get.mockResolvedValue({ ...RUN, snapshot: { task: 'time_series' } });
    api.plotForRun.mockResolvedValue({ figure: { data: [], layout: {} } });
    api.trials.mockResolvedValue({ run_id: 'r1', items: [] });
    at('/runs/r1?tab=forecast', '/runs/:runId', <RunPage />);
    await screen.findByText(pseudo('Diagnostics for the time-series model.'));
    const allow = ['r1', 'House prices', ...FORMATTED];
    expectNoRawLiterals(document.body, { allow });
    await userEvent.click(screen.getByRole('radio', { name: pseudo('ACF / PACF') }));
    await screen.findByText(pseudo('Partial autocorrelation'));
    expectNoRawLiterals(document.body, { allow });
  });
});

describe('Spanish', () => {
  afterEach(async () => {
    await act(() => setLanguage('en'));
  });

  it('renders the run page in Spanish', async () => {
    api.trials.mockResolvedValue({ run_id: 'r1', items: [trialRow('ridge')] });
    await act(() => setLanguage('es'));
    expect(i18n.language).toBe('es');
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { render } = await import('@testing-library/react');
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/runs/r1']}>
          <Routes>
            <Route path="/runs/:runId" element={<RunPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Mejor modelo')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Ranking/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Desplegar el mejor modelo' })).toBeInTheDocument();
  });
});
