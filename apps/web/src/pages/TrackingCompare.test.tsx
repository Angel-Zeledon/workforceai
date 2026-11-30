import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TrackingCompare } from './TrackingCompare';

const compare = vi.fn();
vi.mock('@/api/endpoints', () => ({
  trackingApi: { compare: (...a: unknown[]) => compare(...a) },
}));

const DATA = {
  runs: [
    { id: 'r1', name: 'baseline', status: 'succeeded' },
    { id: 'r2', name: 'wider', status: 'succeeded' },
  ],
  params: [
    { key: 'lr', values: ['0.1', '0.2'], differs: true },
    { key: 'optimizer', values: ['adam', 'adam'], differs: false },
    { key: 'dropout', values: [null, '0.3'], differs: true },
  ],
  metrics: [{ key: 'acc', values: [0.8, 0.9] }],
  series: {
    acc: [
      [{ step: 0, value: 0.6, timestamp: 1 }, { step: 1, value: 0.8, timestamp: 2 }],
      [{ step: 0, value: 0.7, timestamp: 1 }, { step: 1, value: 0.9, timestamp: 2 }],
    ],
  },
};

function renderPage(runs = 'r1,r2') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/workspaces/w1/projects/p1/tracking/compare?runs=${runs}`]}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/tracking/compare" element={<TrackingCompare />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('TrackingCompare', () => {
  beforeEach(() => compare.mockReset().mockResolvedValue(DATA));

  it('asks the server to compare the runs of the URL', async () => {
    renderPage();
    await screen.findByText('Final metrics');
    expect(compare).toHaveBeenCalledWith(['r1', 'r2']);
  });

  it('shows only the params that differ until asked for all', async () => {
    renderPage();
    const [params] = await screen.findAllByRole('table');
    expect(within(params!).getByText('lr')).toBeInTheDocument();
    expect(within(params!).getByText('dropout')).toBeInTheDocument();
    expect(within(params!).queryByText('optimizer')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Only differences' }));
    expect(within(params!).getByText('optimizer')).toBeInTheDocument();
  });

  it('lists the final metric of each run and an overlaid chart', async () => {
    renderPage();
    const tables = await screen.findAllByRole('table');
    const finals = tables[1]!;
    expect(within(finals).getByText('acc')).toBeInTheDocument();
    expect(within(finals).getByText('0.8000')).toBeInTheDocument();
    expect(within(finals).getByText('0.9000')).toBeInTheDocument();
    const chart = screen.getByRole('img');
    expect(chart.querySelectorAll('path')).toHaveLength(2);
  });

  it('asks for more runs when fewer than two are picked', async () => {
    renderPage('r1');
    expect(await screen.findByText(/Pick two or more runs from code/)).toBeInTheDocument();
    expect(compare).not.toHaveBeenCalled();
  });
});
