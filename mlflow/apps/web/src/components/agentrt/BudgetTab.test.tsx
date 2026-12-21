import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { agent } from './shipFixtures';

const api = vi.hoisted(() => ({ patch: vi.fn() }));
vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), agentApi: api }));

import { BudgetTab } from './BudgetTab';

beforeEach(() => {
  vi.clearAllMocks();
  api.patch.mockResolvedValue(agent);
});

async function save(text: string) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <BudgetTab wsId="w1" agent={{ ...agent, monthly_budget_usd: null }} canWrite />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await userEvent.type(document.getElementById('agent-budget') as HTMLInputElement, text);
  await userEvent.click(screen.getByRole('button', { name: 'Save' }));
}

it('saves a decimal comma as written', async () => {
  await save('12,5');
  await waitFor(() => expect(api.patch).toHaveBeenCalledWith('w1', agent.id, { monthly_budget_usd: 12.5 }));
});

it.each(['-5', 'abc'])('does not remove the limit when it reads %s', async (text) => {
  await save(text);
  expect(await screen.findByRole('alert')).toBeInTheDocument();
  expect(api.patch).not.toHaveBeenCalled();
});
