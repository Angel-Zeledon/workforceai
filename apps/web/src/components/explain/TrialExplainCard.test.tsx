import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TrialExplainCard } from './TrialExplainCard';

const explain = vi.fn();
vi.mock('@/api/trialInsights', () => ({ trialInsightsApi: { explain: (...a: unknown[]) => explain(...a) } }));

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <TrialExplainCard trialId="t1" />
    </QueryClientProvider>,
  );
}

describe('TrialExplainCard', () => {
  it('lists the importance of each column and flags overfitting', async () => {
    explain.mockResolvedValue({
      status: 'ok',
      importance: [
        { column: 'age', mean: 0.2, std: 0.01 },
        { column: 'city', mean: 0.05, std: 0.02 },
      ],
      overfit: { metric: 'Accuracy', train: 0.99, holdout: 0.8, flagged: true },
      shap: [],
    });
    renderCard();
    expect(await screen.findByText('age')).toBeInTheDocument();
    expect(screen.getByText('city')).toBeInTheDocument();
    expect(screen.getByText(/may be memorising/)).toBeInTheDocument();
    expect(screen.getByText(/SHAP summary is also stored/)).toBeInTheDocument();
  });

  it('says so when nothing was stored (404)', async () => {
    explain.mockResolvedValue(null);
    renderCard();
    expect(await screen.findByText(/No explanation was stored/)).toBeInTheDocument();
  });

  it('says so when the computation failed', async () => {
    explain.mockResolvedValue({ status: 'failed' });
    renderCard();
    expect(await screen.findByText(/could not be computed/)).toBeInTheDocument();
  });
});
