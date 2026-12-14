import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RunBreadthOptions } from './RunBreadthOptions';

vi.mock('@/api/endpoints', () => ({ computeAgentsApi: { list: async () => [{ id: 'a1', name: 'GPU box', status: 'online' }] } }));
vi.mock('@/api/modelBreadth', () => ({
  modelBreadthApi: {
    metrics: async () => [{ id: 'm1', name: 'cost', kind: 'python', greater_is_better: false }],
    neural: async () => ({ available: false }),
    estimators: async () => [],
  },
}));

describe('RunBreadthOptions', () => {
  it('hides neural networks when absent and asks for an agent for a Python metric', async () => {
    const onChange = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RunBreadthOptions wsId="ws" onChange={onChange} />
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole('checkbox', { name: 'cost' }));
    expect(screen.queryByRole('checkbox', { name: /neural/i })).toBeNull();
    await waitFor(() =>
      expect(onChange).toHaveBeenLastCalledWith({ planParams: { custom_metrics: ['m1'] }, computeAgentId: null, blocked: true }),
    );
  });
});
