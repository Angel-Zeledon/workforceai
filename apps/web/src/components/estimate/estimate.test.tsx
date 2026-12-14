import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { CostPrice } from '@/api/costs';
import { RunEstimateCard } from './RunEstimateCard';
import { TrainingJobEstimate } from './TrainingJobEstimate';
import { jobCeiling, positiveNumber, priceFor, serverCost } from './estimate.helpers';

const price = (target: string, over: Partial<CostPrice> = {}): CostPrice => ({
  id: target,
  target,
  cpu_hour: 0.1,
  gpu_hour: 2,
  mem_gb_hour: 0.01,
  default_cpu_cores: 2,
  default_mem_gb: 4,
  currency: 'USD',
  ...over,
});

const estimate = vi.fn(async (..._a: unknown[]) => ({ low: 60, expected: 120, high: 600, basis: 'history', n_samples: 12 }));
const prices = vi.fn(async () => ({ targets: ['server'], currency: 'USD', prices: [price('server')] }));
vi.mock('@/api/runInsights', () => ({ runInsightsApi: { estimate: (b: unknown) => estimate(b) } }));
vi.mock('@/api/costs', async (orig) => ({
  ...(await orig<typeof import('@/api/costs')>()),
  costsApi: { prices: () => prices() },
}));

const wrap = (ui: React.ReactNode) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter>{ui}</MemoryRouter>
  </QueryClientProvider>
);

describe('RunEstimateCard', () => {
  it('asks for a range with the data shape and prices it with the server price', async () => {
    render(wrap(<RunEstimateCard workspaceId="w1" task="classification" rows={5000} cols={12} />));
    expect(await screen.findByText(/1m 00s to 10m 00s/)).toBeTruthy();
    expect(estimate).toHaveBeenCalledWith(expect.objectContaining({ workspace_id: 'w1', task: 'classification', n_rows: 5000, n_cols: 12, models: ['compare'] }));
    expect(screen.getByText(/Measured on 12 finished runs/)).toBeTruthy();
    // 60 s .. 600 s at (0.1 * 2 + 0.01 * 4) USD per hour
    expect(await screen.findByText(/0\.0040 USD to 0\.04 USD/)).toBeTruthy();
  });

  it('waits for a dataset before asking', () => {
    estimate.mockClear();
    render(wrap(<RunEstimateCard workspaceId="w1" task="classification" rows={null} cols={null} />));
    expect(screen.getByText(/Pick a dataset/)).toBeTruthy();
    expect(estimate).not.toHaveBeenCalled();
  });
});

describe('TrainingJobEstimate', () => {
  it('shows the ceiling of the job: nodes x GPUs x time limit, priced', async () => {
    prices.mockResolvedValueOnce({ targets: ['agent'], currency: 'USD', prices: [price('agent')] });
    render(wrap(<TrainingJobEstimate workspaceId="w1" nodes="2" gpuCount="4" cpu="8" memoryGb="32" timeoutMinutes="90" />));
    expect(await screen.findByText(/Up to 12\.0 GPU-hours and 24\.0 CPU-hours/)).toBeTruthy();
    expect(await screen.findByText(/Up to .* USD at your prices/)).toBeTruthy();
    expect(screen.getByText(/A job that ends sooner costs less/)).toBeTruthy();
  });

  it('asks for a time limit first', () => {
    render(wrap(<TrainingJobEstimate workspaceId="w1" nodes="1" gpuCount="0" cpu="" memoryGb="" timeoutMinutes="" />));
    expect(screen.getByText(/Set a time limit/)).toBeTruthy();
  });
});

describe('estimate helpers', () => {
  it('picks the first configured price and prices server seconds', () => {
    expect(priceFor([price('default')], ['server', 'default'])?.target).toBe('default');
    expect(priceFor([], ['server'])).toBeNull();
    expect(serverCost(3600, price('server'))).toBeCloseTo(0.24);
  });
  it('computes a ceiling without a price as hours only', () => {
    const c = jobCeiling({ nodes: 2, gpuCount: 1, cpu: null, memoryGb: null, timeoutMinutes: 60 }, null);
    expect(c).toEqual({ gpuHours: 2, cpuHours: 2, cost: null, currency: null });
  });
  it('reads positive numbers only', () => {
    expect(positiveNumber('1,5')).toBe(1.5);
    expect(positiveNumber('')).toBeNull();
    expect(positiveNumber('-2')).toBeNull();
    expect(positiveNumber('x')).toBeNull();
  });
});
