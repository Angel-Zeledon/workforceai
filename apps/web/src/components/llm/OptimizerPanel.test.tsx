import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { OptimizerPanel } from './OptimizerPanel';
import { CostsPanel } from './CostsPanel';

const put = vi.fn();
const putRoute = vi.fn();

vi.mock('@/api/llmEndpoints', () => ({
  llmApi: { providers: () => Promise.resolve([{ id: 'p1', name: 'Team OpenAI' }]) },
}));
vi.mock('@/api/llmOptimizer', () => ({
  llmOptimizerApi: {
    get: () =>
      Promise.resolve({
        cache: { enabled: false, mode: 'exact', ttl_seconds: 3600, threshold: 0.95, max_entries: 1000, scope: 'endpoint', max_temperature: 0.3 },
        routing: null,
        stats: { entries: 2, hits: 5, saved_micro: 1_500_000 },
        limits: { cache_enabled: true, max_ttl_seconds: 86400, max_entries: 1000, workspace_entries: 2, workspace_cap: 500 },
      }),
    putCache: (...a: unknown[]) => put(...a),
    putRouting: (...a: unknown[]) => putRoute(...a),
    deleteCache: vi.fn(),
    deleteRouting: vi.fn(),
    purgeCache: vi.fn(),
    costs: () =>
      Promise.resolve({
        days: 30,
        totals: { calls: 10, input_tokens: 1, output_tokens: 1, cost_micro: 2_000_000, cache_hits: 4, routed: 3, fallbacks: 1, saved_micro: 500_000, errors: 0, spend_without_optimizer_micro: 2_500_000, cache_hit_rate: 0.4, fallback_rate: 0.1 },
        daily: [],
        by_endpoint: [{ endpoint: 'support', calls: 10, input_tokens: 1, output_tokens: 1, cost_micro: 2_000_000, cache_hits: 4, routed: 3, fallbacks: 1, saved_micro: 500_000, errors: 0 }],
        by_model: [],
        budgets: [{ endpoint_id: 'e1', endpoint: 'support', budget_micro: 5_000_000, spent_micro: 2_000_000, reserved_micro: 0 }],
      }),
  },
}));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: () => <div data-testid="figure" /> }));

const endpoint = { id: 'e1', name: 'support', primary_provider_id: 'p1', primary_model: 'gpt-4o-mini' } as never;

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe('<OptimizerPanel>', () => {
  beforeEach(() => {
    put.mockReset().mockResolvedValue({});
    putRoute.mockReset().mockResolvedValue({});
  });

  it('shows the cache stats and turns the cache on with the chosen mode', async () => {
    render(wrap(<OptimizerPanel wsId="w1" endpoint={endpoint} canWrite />));
    expect(await screen.findByText('Answer cache')).toBeTruthy();
    expect(screen.getByText('5')).toBeTruthy();
    await userEvent.selectOptions(screen.getByLabelText('Match'), 'semantic');
    await userEvent.click(screen.getAllByRole('button', { name: 'Turn on' })[0]);
    await waitFor(() => expect(put).toHaveBeenCalled());
    expect(put.mock.calls[0][1]).toMatchObject({ enabled: true, mode: 'semantic' });
  });

  it('needs a cheap model before routing can be turned on', async () => {
    render(wrap(<OptimizerPanel wsId="w1" endpoint={endpoint} canWrite />));
    await screen.findByText('Cheap-first routing');
    const on = screen.getAllByRole('button', { name: 'Turn on' })[1];
    expect((on as HTMLButtonElement).disabled).toBe(true);
    await userEvent.type(screen.getByLabelText('Cheap model'), 'gpt-4.1-nano');
    expect((on as HTMLButtonElement).disabled).toBe(false);
    await userEvent.click(on);
    await waitFor(() => expect(putRoute).toHaveBeenCalled());
    expect(putRoute.mock.calls[0][1]).toMatchObject({ cheap_model: 'gpt-4.1-nano', cheap_provider_id: 'p1' });
  });

  it('hides the controls from people who cannot manage endpoints', async () => {
    render(wrap(<OptimizerPanel wsId="w1" endpoint={endpoint} canWrite={false} />));
    await screen.findByText('Answer cache');
    expect(screen.queryByLabelText('Match')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Turn on' })).toBeNull();
  });
});

describe('<CostsPanel>', () => {
  it('shows spend, savings and budgets', async () => {
    render(wrap(<CostsPanel wsId="w1" />));
    expect(await screen.findByText('Gateway costs')).toBeTruthy();
    expect((await screen.findAllByText('$2.0000')).length).toBeGreaterThan(0);
    expect(screen.getByText('40.0%')).toBeTruthy();
    expect(screen.getByText('$2.0000 of $5.0000')).toBeTruthy();
    expect(screen.getByTestId('figure')).toBeTruthy();
  });
});
