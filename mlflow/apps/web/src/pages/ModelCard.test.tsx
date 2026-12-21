import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', () => ({
  runsApi: { get: vi.fn(), promote: vi.fn() },
  plotsApi: { registry: vi.fn(), forRun: vi.fn() },
  projectMembersApi: { access: vi.fn() },
}));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: () => null }));

import { plotsApi, projectMembersApi, runsApi } from '@/api/endpoints';
import { ModelCard } from './ModelCard';

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/runs/r1/model-card']}>
        <Routes>
          <Route path="/runs/:runId/model-card" element={<ModelCard />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('ModelCard KPI strip', () => {
  beforeEach(() => {
    vi.mocked(plotsApi.registry).mockResolvedValue({ tasks: {} } as never);
  });

  it('shows the best model, not the baseline row that sorts first', async () => {
    vi.mocked(runsApi.get).mockResolvedValue({
      id: 'r1',
      status: 'succeeded',
      snapshot: { task: 'classification' },
      leaderboard: [
        { Model: 'dummy', Baseline: true, Accuracy: 0.95, F1: 0.1 },
        { Model: 'lr', Accuracy: 0.9, F1: 0.8 },
      ],
    } as never);

    renderCard();

    expect(await screen.findByText('0.9000')).toBeInTheDocument();
    expect(screen.getByText('0.8000')).toBeInTheDocument();
    expect(screen.queryByText('0.9500')).not.toBeInTheDocument();
    expect(screen.queryByText('0.1000')).not.toBeInTheDocument();
  });

  it('shows the empty state when only the baseline succeeded', async () => {
    vi.mocked(runsApi.get).mockResolvedValue({
      id: 'r1',
      status: 'succeeded',
      snapshot: { task: 'classification' },
      leaderboard: [{ Model: 'dummy', Baseline: true, Accuracy: 0.95 }],
    } as never);

    renderCard();

    // The empty state also shows while the run loads; wait for the run first.
    expect(await screen.findByText(/Diagnostics for the model produced/)).toBeInTheDocument();
    expect(screen.getByText(/No metric summary yet/)).toBeInTheDocument();
    expect(screen.queryByText('0.9500')).not.toBeInTheDocument();
  });
});

describe('ModelCard promote', () => {
  const unpromoted = {
    id: 'r1',
    project_id: 'p1',
    status: 'succeeded',
    snapshot: { task: 'classification' },
    leaderboard: [{ Model: 'dummy', Baseline: true, Accuracy: 0.95 }],
  } as never;

  beforeEach(() => {
    vi.mocked(plotsApi.registry).mockResolvedValue({ tasks: { classification: ['confusion_matrix'] } } as never);
    vi.mocked(runsApi.get).mockResolvedValue(unpromoted);
    // The API's real answer; the text shown is translated, so only the code identifies it.
    vi.mocked(plotsApi.forRun).mockRejectedValue(
      Object.assign(new Error('Request failed with status code 404'), {
        isAxiosError: true,
        response: { status: 404, data: { detail: 'x', code: 'no_saved_pipeline_for_this_run_call', params: {} } },
      }),
    );
  });

  it('offers Promote to editors', async () => {
    vi.mocked(projectMembersApi.access).mockResolvedValue({ can_edit: true, can_manage: false } as never);
    renderCard();
    expect(await screen.findByRole('button', { name: 'Promote this run' })).toBeInTheDocument();
  });

  it('hides Promote from viewers and explains why', async () => {
    vi.mocked(projectMembersApi.access).mockResolvedValue({ can_edit: false, can_manage: false } as never);
    renderCard();
    expect(await screen.findByText(/read-only/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Promote this run' })).not.toBeInTheDocument();
  });
});
