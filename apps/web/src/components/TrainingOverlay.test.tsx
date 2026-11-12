import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TrainingOverlay } from './TrainingOverlay';

const getRun = vi.fn();
const trials = vi.fn();
vi.mock('@/api/endpoints', () => ({
  runsApi: { get: (id: string) => getRun(id), trials: (id: string) => trials(id) },
}));

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/x']}>
        <Routes>
          <Route
            path="/x"
            element={<TrainingOverlay runId="r1" onBackground={() => {}} onBackToAlgorithms={() => {}} />}
          />
          <Route path="/runs/:id/results" element={<p>results page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const tr = (model_id: string, status: string, duration_ms: number | null, is_baseline = false) => ({
  id: model_id, model_id, status, duration_ms, is_baseline,
});

afterEach(() => vi.clearAllMocks());

describe('TrainingOverlay', () => {
  it('shows k of N, model and ETA from the API', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({
      items: [tr('dummy', 'succeeded', 100, true), tr('lr', 'succeeded', 60000, false), tr('rf', 'running', null), tr('knn', 'queued', null)],
    });
    mount();
    expect(await screen.findByText(/2 of 3/)).toBeInTheDocument();
    expect(screen.getByText(/rf/)).toBeInTheDocument();
    expect(screen.getByText(/About 2 min left/)).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50');
  });

  it('shows estimating text before any finish', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'running', null)] });
    mount();
    expect(await screen.findByText(/Estimating time left/)).toBeInTheDocument();
  });

  it('navigates to results on success', async () => {
    getRun.mockResolvedValue({ status: 'succeeded', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'succeeded', 10)] });
    mount();
    expect(await screen.findByText('results page')).toBeInTheDocument();
  });

  it('shows the error with a back button on failure', async () => {
    getRun.mockResolvedValue({ status: 'failed', error: 'boom' });
    trials.mockResolvedValue({ items: [] });
    mount();
    expect(await screen.findByText('boom')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Back to algorithms' })).toBeInTheDocument();
  });
});
