import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const ship = vi.hoisted(() => ({ costs: vi.fn() }));
vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), agentShipApi: ship }));

import { AgentCostsSection } from './AgentCostsSection';

beforeEach(() => {
  vi.clearAllMocks();
  ship.costs.mockResolvedValue({
    days: 30,
    since: '2026-11-13T00:00:00Z',
    total_usd: 1.25,
    items: [
      { agent_id: 'a1', name: 'reviewer', status: 'active', runs: 12, tokens_in: 5000, tokens_out: 800, cost_usd: 1.25, tool_calls: 30, month_spent_usd: 2, monthly_budget_usd: 4, budget_used: 0.5 },
      { agent_id: 'a2', name: 'helper', status: 'archived', runs: 0, tokens_in: 0, tokens_out: 0, cost_usd: 0, tool_calls: 0, month_spent_usd: 0, monthly_budget_usd: null, budget_used: null },
    ],
  });
});

describe('AgentCostsSection', () => {
  it('shows one row per agent with budget use and links to the agent', async () => {
    const user = userEvent.setup();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AgentCostsSection wsId="w1" />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const link = await screen.findByRole('link', { name: 'reviewer' });
    expect(link).toHaveAttribute('href', '/workspaces/w1/agents/a1');
    expect(screen.getByText('50%')).toBeInTheDocument();
    expect(screen.getByText('US$ 4.00')).toBeInTheDocument();
    expect(screen.getByText('5,000')).toBeInTheDocument();
    expect(screen.getByText('Total: US$ 1.25')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'helper' })).toBeInTheDocument();
    expect(ship.costs).toHaveBeenCalledWith('w1', 30);

    await user.selectOptions(screen.getByLabelText('Days counted'), '7');
    await waitFor(() => expect(ship.costs).toHaveBeenCalledWith('w1', 7));
  });
});
