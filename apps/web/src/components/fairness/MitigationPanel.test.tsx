import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MitigationPanel } from './MitigationPanel';

const mitigate = vi.fn(async () => ({
  id: 'm1', method: 'reweighing', column: 'sex', criterion: null,
  before: { groups: [], disparity: { selection_rate: 0.3 } },
  after: { groups: [], disparity: { selection_rate: 0.05 } },
  warnings: [], new_trial_id: 't2',
}));
vi.mock('@/api/modelBreadth', () => ({
  modelBreadthApi: { mitigations: async () => ({ items: [] }), mitigate: (...a: unknown[]) => mitigate(...(a as [])) },
}));

describe('MitigationPanel', () => {
  it('applies reweighing and shows the gap before and after', async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MitigationPanel runId="r1" trialId="t1" />
      </QueryClientProvider>,
    );
    await userEvent.type(screen.getByLabelText(/group column/i), 'sex');
    await userEvent.click(screen.getByRole('button', { name: /apply/i }));
    await waitFor(() => expect(screen.getByText('30.0%')).toBeTruthy());
    expect(screen.getByText('5.0%')).toBeTruthy();
    expect(mitigate).toHaveBeenCalledWith('r1', 't1', expect.objectContaining({ method: 'reweighing', column: 'sex' }));
  });
});
