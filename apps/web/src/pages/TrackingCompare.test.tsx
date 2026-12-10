import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TrackingCompare } from './TrackingCompare';

const compare = vi.fn();
const previewFile = vi.fn();
vi.mock('@/api/trackingReports', async (orig) => ({
  ...(await orig<typeof import('@/api/trackingReports')>()),
  trackingReportsApi: {
    compare: (...a: unknown[]) => compare(...a),
    previewFile: (...a: unknown[]) => previewFile(...a),
  },
}));

const pts = (a: number, b: number) => [
  { step: 0, value: a, timestamp: 1000 },
  { step: 1, value: b, timestamp: 3000 },
];

const DATA = {
  runs: [
    { id: 'r1', name: 'baseline', status: 'succeeded', confusion_matrices: ['val.json'] },
    { id: 'r2', name: 'wider', status: 'succeeded', confusion_matrices: ['val.json'] },
    { id: 'r3', name: 'deeper', status: 'succeeded' },
  ],
  params: [
    { key: 'optimizer', values: ['adam', 'adam', 'adam'], differs: false },
    { key: 'lr', values: ['0.1', '0.2', '0.3'], differs: true },
    { key: 'act', values: ['relu', 'tanh', null], differs: true },
  ],
  metrics: [
    { key: 'acc', values: [0.8, 0.9, 0.85] },
    { key: 'loss', values: [0.5, 0.3, 0.4] },
  ],
  series: {
    acc: [pts(0.6, 0.8), pts(0.7, 0.9), pts(0.65, 0.85)],
    loss: [pts(0.9, 0.5), pts(0.8, 0.3), pts(0.85, 0.4)],
    'system/cpu': [pts(10, 20), pts(11, 21), pts(12, 22)],
  },
};

function renderPage(runs = 'r1,r2,r3') {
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

const tab = (name: string) => screen.findByRole('tab', { name });

describe('TrackingCompare', () => {
  beforeEach(() => {
    compare.mockReset().mockResolvedValue(DATA);
    previewFile.mockReset().mockResolvedValue({ kind: 'confusion_matrix', labels: ['a', 'b'], matrix: [[5, 1], [2, 7]] });
  });

  it('asks the server to compare all the runs of the URL', async () => {
    renderPage();
    await tab('Params');
    expect(compare).toHaveBeenCalledWith(['r1', 'r2', 'r3']);
  });

  it('offers the six views as tabs', async () => {
    renderPage();
    const names = (await screen.findAllByRole('tab')).map((t) => t.textContent);
    expect(names).toEqual(['Params', 'Metrics', 'Parallel coordinates', 'Scatter', 'Confusion matrices', 'System']);
  });

  it('shows only the params that differ, differing first, until asked for all', async () => {
    renderPage();
    const toggle = await screen.findByRole('checkbox', { name: 'Only differences' });
    expect(toggle).toBeChecked();
    const table = screen.getByRole('table');
    expect(within(table).queryByText('optimizer')).not.toBeInTheDocument();
    expect(within(table).getByText('lr')).toBeInTheDocument();
    expect(within(table).getByText('act')).toBeInTheDocument();
    await userEvent.click(toggle);
    const keys = within(screen.getByRole('table'))
      .getAllByRole('row')
      .slice(1)
      .map((r) => within(r).getAllByRole('cell')[0]!.textContent);
    expect(keys).toEqual(['lr', 'act', 'optimizer']);
  });

  it('marks the best run of each metric (lower loss, higher accuracy) and overlays the curves', async () => {
    renderPage();
    await userEvent.click(await tab('Metrics'));
    const table = screen.getAllByRole('table')[0]!;
    const acc = within(table).getByText('acc').closest('tr')!;
    expect(acc.querySelectorAll('[data-best]')).toHaveLength(1);
    expect(within(acc).getAllByRole('cell')[2]).toHaveAttribute('data-best', 'true');
    const loss = within(table).getByText('loss').closest('tr')!;
    expect(within(loss).getAllByRole('cell')[2]).toHaveAttribute('data-best', 'true');
    // one chart per metric (system metrics have their own tab), three lines each
    const charts = screen.getAllByRole('img');
    expect(charts).toHaveLength(2);
    expect(charts[0]!.querySelectorAll('path')).toHaveLength(3);
  });

  it('draws parallel coordinates with a polyline per run and lets the axes be chosen', async () => {
    renderPage();
    await userEvent.click(await tab('Parallel coordinates'));
    const svg = await screen.findByTestId('parallel-svg');
    expect(svg.querySelectorAll('path[data-run-id]')).toHaveLength(3);
    const before = svg.querySelectorAll('[data-axis]').length;
    expect(before).toBeGreaterThanOrEqual(2);
    const chooser = screen.getByRole('group', { name: 'Axes' });
    const cbs = within(chooser).getAllByRole('checkbox');
    const checked = cbs.find((c) => (c as HTMLInputElement).checked)!;
    await userEvent.click(checked);
    expect(screen.getByTestId('parallel-svg').querySelectorAll('[data-axis]').length).toBe(before - 1);
  });

  it('plots a scatter with one point per run and x / y pickers over params and metrics', async () => {
    renderPage();
    await userEvent.click(await tab('Scatter'));
    const x = await screen.findByLabelText('X axis');
    const y = screen.getByLabelText('Y axis');
    expect(within(x).getAllByRole('option').map((o) => o.textContent)).toEqual(['optimizer', 'lr', 'act', 'acc', 'loss']);
    expect(screen.getByTestId('scatter-svg').querySelectorAll('circle[data-run-id]')).toHaveLength(3);
    await userEvent.selectOptions(x, 'params.act');
    await userEvent.selectOptions(y, 'metrics.loss');
    // r3 has no `act`, so only two runs have both values
    expect(screen.getByTestId('scatter-svg').querySelectorAll('circle[data-run-id]')).toHaveLength(2);
  });

  it('shows the matrices of the runs that logged one, picked by name', async () => {
    renderPage();
    await userEvent.click(await tab('Confusion matrices'));
    expect(await screen.findAllByRole('table', { name: /confusion|matrix/i })).toHaveLength(2);
    expect(previewFile).toHaveBeenCalledWith('r1', 'confusion_matrices/val.json');
    expect(previewFile).toHaveBeenCalledWith('r2', 'confusion_matrices/val.json');
    expect(previewFile).not.toHaveBeenCalledWith('r3', expect.anything());
  });

  it('overlays system metrics on their own tab', async () => {
    renderPage();
    await userEvent.click(await tab('System'));
    const charts = await screen.findAllByRole('img');
    expect(charts).toHaveLength(1);
    expect(charts[0]!.querySelectorAll('path')).toHaveLength(3);
  });

  it('disables the matrices and system tabs when no run has any', async () => {
    compare.mockResolvedValue({
      ...DATA,
      runs: DATA.runs.map((r) => ({ id: r.id, name: r.name, status: r.status })),
      series: { acc: DATA.series.acc },
    });
    renderPage();
    expect(await tab('Confusion matrices')).toBeDisabled();
    expect(await tab('System')).toBeDisabled();
  });

  it('asks for more runs when fewer than two are picked', async () => {
    renderPage('r1');
    expect(await screen.findByText(/Pick two or more runs from code/)).toBeInTheDocument();
    expect(compare).not.toHaveBeenCalled();
  });

  it('accepts up to 20 runs and ignores the rest', async () => {
    const ids = Array.from({ length: 22 }, (_, i) => `r${i}`);
    renderPage(ids.join(','));
    await tab('Params');
    expect(compare).toHaveBeenCalledWith(ids.slice(0, 20));
    expect(screen.getByText('Only the first 20 runs are compared.')).toBeInTheDocument();
  });
});
