import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DeploymentCostCard } from './DeploymentCostCard';

const deploymentCost = vi.hoisted(() => vi.fn());

vi.mock('@/api/costs', async (orig) => ({
  ...(await orig<typeof import('@/api/costs')>()),
  costsApi: { deploymentCost },
}));

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <DeploymentCostCard deploymentId="d1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe('<DeploymentCostCard>', () => {
  it('shows this month, last 30 days, total and hours up', async () => {
    deploymentCost.mockResolvedValue({ total: 30, this_month: 10, last_30_days: 12, hours: 240.5, currency: 'EUR', priced: true });
    renderCard();
    expect(await screen.findByText(/10[.,]00 EUR/)).toBeInTheDocument();
    expect(screen.getByText(/12[.,]00 EUR/)).toBeInTheDocument();
    expect(screen.getByText(/30[.,]00 EUR/)).toBeInTheDocument();
    expect(screen.getByText(/240[.,]5/)).toBeInTheDocument();
    expect(deploymentCost).toHaveBeenCalledWith('d1');
  });

  it('tells you to set a deployment price when nothing is priced', async () => {
    deploymentCost.mockResolvedValue({ total: 0, this_month: 0, last_30_days: 0, hours: 12, currency: 'USD', priced: false });
    renderCard();
    expect(await screen.findByText(/Not priced/)).toBeInTheDocument();
  });

  it('renders nothing when the cost cannot be read (no access, old server)', async () => {
    deploymentCost.mockRejectedValue(new Error('403'));
    const { container } = renderCard();
    await waitFor(() => expect(deploymentCost).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
