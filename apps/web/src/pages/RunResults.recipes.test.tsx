import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: vi.fn(),
    trials: vi.fn(),
    trialDownload: vi.fn(),
    ensembleOptions: vi.fn(),
    createEnsemble: vi.fn(),
  },
  experimentsApi: { get: vi.fn() },
  describeApi: { models: vi.fn(), metrics: vi.fn() },
  pipelineSpecsApi: { get: vi.fn() },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));
vi.mock('@/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ canEdit: true, canManage: true, loading: false, access: undefined }),
}));

import { describeApi, experimentsApi, pipelineSpecsApi, runsApi } from '@/api/endpoints';
import { RunLeaderboard } from './RunResults';
import { useRunResults } from './useRunResults';

function Leaderboard() {
  const { runId = '' } = useParams();
  return <RunLeaderboard data={useRunResults(runId)} />;
}

const trial = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1',
  model_id: id.split('@')[0],
  name: id,
  rank: null,
  metrics: {},
  is_best: false,
  status: 'succeeded',
  started_at: null,
  finished_at: null,
  duration_ms: 1500,
  error: null,
  fitted_pipeline_id: null,
  has_artifact: true,
  size_bytes: 2048,
  kind: 'compare',
  parent_trial_ids: [],
  created_at: null,
  ...over,
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/runs/r1']}>
        <Routes>
          <Route path="/runs/:runId" element={<Leaderboard />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function setTrials(items: unknown[]) {
  vi.mocked(runsApi.trials).mockResolvedValue({ run_id: 'r1', items } as never);
}

const APPLIED = [{ kind: 'auto_scale', columns: ['a'] }];

describe('<RunLeaderboard> recipes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(runsApi.get).mockResolvedValue({
      id: 'r1',
      experiment_id: 'e1',
      project_id: 'p1',
      workspace_id: 'w1',
      status: 'succeeded',
      started_at: null,
      finished_at: null,
      snapshot: { task: 'regression' },
      pipeline_spec_id: 'spec1',
    } as never);
    vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
      supported: false,
      reason: null,
      task: 'regression',
      min_members: 2,
      max_members: 10,
      blend_methods: [],
      meta_learners: [],
      trials: [],
    } as never);
    vi.mocked(experimentsApi.get).mockResolvedValue({ name: 'Houses', task: 'regression', target: 'price' } as never);
    vi.mocked(describeApi.models).mockResolvedValue([{ id: 'knn', name: 'K Neighbors' }] as never);
    vi.mocked(describeApi.metrics).mockResolvedValue([]);
    vi.mocked(pipelineSpecsApi.get).mockResolvedValue({ model_selection: { mode: 'compare' } } as never);
  });

  it('shows a recipe chip per row, in the best card, and the leakage note', async () => {
    setTrials([
      trial('knn', { metrics: { R2: 0.5 }, recipe: { mode: 'base', name: 'Base', applied: APPLIED } }),
      trial('knn@auto', { metrics: { R2: 0.9 }, recipe: { mode: 'auto', name: 'Automatic', applied: APPLIED } }),
      trial('knn@robust', {
        metrics: { R2: 0.7 },
        recipe: { mode: 'custom', variant_id: 'robust', name: 'Robust scaling', applied: APPLIED },
      }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    // The recipe is the chip, not repeated in brackets after the name.
    expect(screen.getByRole('heading', { level: 2 }).textContent).toMatch(/(K Neighbors|knn)/);
    expect(screen.getByRole('heading', { level: 2 }).textContent).not.toMatch(/\(Automatic\)/);
    const table = screen.getByRole('table');
    const chips = within(table).getAllByTestId('recipe-chip').map((c) => c.textContent);
    expect(chips.sort()).toEqual(['Automatic', 'Base', 'Robust scaling']);
    expect(screen.getByTestId('leak-free-note').textContent).toContain('Validated without leakage');
    expect(screen.getByRole('button', { name: 'About Validated without leakage' })).toBeInTheDocument();
  });

  it('filters the rows by recipe', async () => {
    setTrials([
      trial('knn', { metrics: { R2: 0.5 }, recipe: { mode: 'base', name: 'Base' } }),
      trial('knn@auto', { metrics: { R2: 0.9 }, recipe: { mode: 'auto', name: 'Automatic' } }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    const table = () => screen.getByRole('table');
    expect(within(table()).getAllByTestId('recipe-chip')).toHaveLength(2);
    await userEvent.selectOptions(screen.getByLabelText('Transformations'), 'Base');
    const chips = within(table()).getAllByTestId('recipe-chip');
    expect(chips).toHaveLength(1);
    expect(chips[0]).toHaveTextContent('Base');
  });

  it('old runs (base only, nothing applied) show no chips, filter or note', async () => {
    setTrials([
      trial('knn', { metrics: { R2: 0.5 }, recipe: { mode: 'base', name: 'Base' } }),
      trial('lr', { metrics: { R2: 0.4 } }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.queryByTestId('recipe-chip')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Transformations')).not.toBeInTheDocument();
    expect(screen.queryByTestId('leak-free-note')).not.toBeInTheDocument();
  });
});
