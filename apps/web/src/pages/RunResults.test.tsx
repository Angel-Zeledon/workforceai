import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', () => ({
  runsApi: { get: vi.fn(), trials: vi.fn(), trialDownload: vi.fn() },
  experimentsApi: { get: vi.fn() },
  describeApi: { models: vi.fn(), metrics: vi.fn() },
}));

import { describeApi, experimentsApi, runsApi } from '@/api/endpoints';
import { RunResults } from './RunResults';

const trial = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1',
  model_id: id,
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
      <MemoryRouter initialEntries={['/runs/r1/results']}>
        <Routes>
          <Route path="/runs/:runId/results" element={<RunResults />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('<RunResults>', () => {
  beforeEach(() => {
    vi.mocked(runsApi.get).mockResolvedValue({
      id: 'r1',
      experiment_id: 'e1',
      project_id: 'p1',
      workspace_id: 'w1',
      status: 'succeeded',
      started_at: null,
      finished_at: null,
      snapshot: { task: 'regression' },
    } as never);
    vi.mocked(experimentsApi.get).mockResolvedValue({
      name: 'House prices',
      task: 'regression',
      target: 'price',
    } as never);
    vi.mocked(describeApi.models).mockResolvedValue([]);
    vi.mocked(describeApi.metrics).mockResolvedValue([]);
  });

  it('highlights the lowest RMSE and shows the failed-trial error on expand', async () => {
    vi.mocked(runsApi.trials).mockResolvedValue({
      run_id: 'r1',
      items: [
        trial('ridge', { metrics: { RMSE: 3.2 } }),
        trial('lasso', { metrics: { RMSE: 1.1 } }),
        trial('broken', {
          status: 'failed',
          error: 'ValueError: boom',
          has_artifact: false,
          size_bytes: null,
        }),
      ],
    } as never);
    renderPage();
    expect(await screen.findByText('Best model')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('lasso');
    expect(screen.getByRole('button', { name: /download/i })).toBeInTheDocument();
    expect(screen.queryByText(/boom/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /show error/i }));
    expect(screen.getByText(/ValueError: boom/)).toBeInTheDocument();
  });
});
