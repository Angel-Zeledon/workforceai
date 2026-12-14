import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Costs } from './Costs';

const m = vi.hoisted(() => ({
  prices: vi.fn(),
  putPrice: vi.fn(),
  deletePrice: vi.fn(),
  summary: vi.fn(),
  idle: vi.fn(),
  budgets: vi.fn(),
  createBudget: vi.fn(),
  deleteBudget: vi.fn(),
  alerts: vi.fn(),
  downloadFile: vi.fn(),
}));

vi.mock('@/api/agentrt', async (orig) => ({
  ...(await orig<typeof import('@/api/agentrt')>()),
  agentShipApi: { costs: () => Promise.resolve({ days: 30, since: '', total_usd: 0, items: [] }) },
}));

vi.mock('@/api/costs', async (orig) => ({
  ...(await orig<typeof import('@/api/costs')>()),
  downloadFile: m.downloadFile,
  costsApi: {
    prices: m.prices,
    putPrice: m.putPrice,
    deletePrice: m.deletePrice,
    summary: m.summary,
    idle: m.idle,
    budgets: m.budgets,
    createBudget: m.createBudget,
    deleteBudget: m.deleteBudget,
    alerts: m.alerts,
    csvUrl: () => '/x.csv',
  },
}));

const summary = {
  group_by: 'kind',
  currency: 'EUR',
  total: 12.5,
  compute_total: 10,
  llm_total: 2.5,
  cpu_hours: 100,
  gpu_hours: 0,
  mem_gb_hours: 40,
  items: [
    { key: 'trial', name: null, cost: 10, llm_cost: 0, total: 10, cpu_hours: 100, gpu_hours: 0, mem_gb_hours: 40, seconds: 1, input_tokens: 0, output_tokens: 0, llm_calls: 0 },
  ],
};
const budget = {
  id: 'b1', name: 'Team cap', scope_kind: 'workspace', scope_id: 'w', amount: 100, currency: 'EUR', warn_pct: 80,
  block_new_jobs: true, include_llm: true, enabled: true, spent: 120, percent: 120, state: 'exceeded', blocking: true,
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/w/ws1/costs']}>
        <Routes>
          <Route path="/w/:wsId/costs" element={<Costs />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.summary.mockResolvedValue(summary);
  m.prices.mockResolvedValue({ targets: ['default'], currency: 'EUR', prices: [] });
  m.budgets.mockResolvedValue([budget]);
  m.alerts.mockResolvedValue([{ id: 'a1', budget: 'Team cap', level: 'exceeded', period: '2026-12', spent: 120, amount: 100, created_at: '' }]);
  m.idle.mockResolvedValue({
    deployments: [{ id: 'd1', endpoint_slug: 'churn-v1', idle_days: 12, monthly_cost: 20, currency: 'EUR', cost_while_idle: 8 }],
    notebooks: [],
    potential_monthly_saving: 20,
  });
  m.putPrice.mockResolvedValue({});
  m.createBudget.mockResolvedValue(budget);
  m.deleteBudget.mockResolvedValue(undefined);
});

describe('<Costs> settings section', () => {
  it('shows totals, a row per group and asks the summary for this month by type', async () => {
    renderPage();
    expect(await screen.findByText(/12[.,]50 EUR/)).toBeInTheDocument();
    expect(screen.getByText('Training')).toBeInTheDocument();
    await waitFor(() => expect(m.summary).toHaveBeenCalled());
    const [ws, params] = m.summary.mock.calls[0];
    expect(ws).toBe('ws1');
    expect(params.group_by).toBe('kind');
    expect(params.start).toMatch(/-01T00:00:00/);
  });

  it('re-queries when the grouping changes', async () => {
    renderPage();
    await screen.findByText(/12[.,]50 EUR/);
    await userEvent.selectOptions(screen.getByLabelText('Group by'), 'project');
    await waitFor(() => expect(m.summary.mock.calls.some(([, p]) => p.group_by === 'project')).toBe(true));
  });

  it('exports the CSV through the authenticated download', async () => {
    renderPage();
    await screen.findByText(/12[.,]50 EUR/);
    await userEvent.click(screen.getByRole('button', { name: 'Export CSV' }));
    await waitFor(() => expect(m.downloadFile).toHaveBeenCalledWith('/x.csv', 'costs.csv'));
  });

  it('lists budgets with their state, a progress bar and the block warning', async () => {
    renderPage();
    expect(await screen.findByText('Team cap')).toBeInTheDocument();
    expect(screen.getByText('Used up')).toBeInTheDocument();
    expect(screen.getByText('New runs are paused')).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');
    expect(screen.getByText(/Team cap: used up/)).toBeInTheDocument();
  });

  it('creates and deletes a budget', async () => {
    renderPage();
    await screen.findByText('Team cap');
    await userEvent.type(screen.getByLabelText('Name'), 'Research');
    await userEvent.click(screen.getByLabelText(/Pause new runs when used up/));
    await userEvent.click(screen.getByRole('button', { name: 'Add budget' }));
    await waitFor(() => expect(m.createBudget).toHaveBeenCalled());
    const [ws, body] = m.createBudget.mock.calls[0];
    expect(ws).toBe('ws1');
    expect(body).toMatchObject({ name: 'Research', scope_kind: 'workspace', block_new_jobs: true, warn_pct: 80 });
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.deleteBudget).toHaveBeenCalledWith('b1'));
  });

  it('shows idle deployments with their monthly cost', async () => {
    renderPage();
    expect(await screen.findByText('churn-v1')).toBeInTheDocument();
    expect(screen.getByText(/12 days idle/)).toBeInTheDocument();
  });

  it('saves unit prices for a target', async () => {
    renderPage();
    const cpu = await screen.findByLabelText('Default Per CPU-hour');
    await userEvent.clear(cpu);
    await userEvent.type(cpu, '0.04');
    const row = cpu.closest('div.items-end') as HTMLElement;
    await userEvent.click(within(row).getByRole('button', { name: 'Save prices' }));
    await waitFor(() => expect(m.putPrice).toHaveBeenCalled());
    const [ws, target, body] = m.putPrice.mock.calls[0];
    expect([ws, target]).toEqual(['ws1', 'default']);
    expect(body.cpu_hour).toBeCloseTo(0.04);
    expect(body.currency).toBe('USD');
  });

  it('shows the API error when a save is refused', async () => {
    m.putPrice.mockRejectedValue(new Error('Only workspace admins can change prices.'));
    renderPage();
    const cpu = await screen.findByLabelText('Default Per CPU-hour');
    const row = cpu.closest('div.items-end') as HTMLElement;
    await userEvent.click(within(row).getByRole('button', { name: 'Save prices' }));
    expect(await screen.findByText(/Only workspace admins/)).toBeInTheDocument();
  });
});
