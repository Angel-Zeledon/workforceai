import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BacktestLimits } from './BacktestLimits';

const limits = vi.fn();
vi.mock('@/api/backtest', async (orig) => ({
  ...(await orig<typeof import('@/api/backtest')>()),
  backtestApi: { limits: () => limits() },
}));

describe('BacktestLimits', () => {
  it('loads the limits only when opened and lists them', async () => {
    limits.mockResolvedValue({ max_rows: 500000, min_rows: { classification: 30, time_series: 3 }, min_per_class: 5, margin_pct: 5, tasks: [] });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <BacktestLimits />
      </QueryClientProvider>,
    );
    expect(limits).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /what this check needs/i }));
    expect(await screen.findByText(/at least 30 rows/i)).toBeInTheDocument();
    expect(screen.getByText(/500,000 rows/)).toBeInTheDocument();
  });
});
