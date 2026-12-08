import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { TrialGains } from './gainsTypes';

vi.mock('@/api/endpoints', () => ({ runsApi: { trialGains: vi.fn() } }));

import { runsApi } from '@/api/endpoints';
import { GainsSummary } from './GainsSummary';

function gains(over: Partial<TrialGains> = {}): TrialGains {
  return {
    positive_class: 'churn',
    classes: ['churn', 'stay'],
    rows_scored: 100,
    rows_total: 100,
    holdout_period: null,
    rows: 100,
    positives: 20,
    base_rate: 0.2,
    brier: 0.1,
    calibration_gap: 0.02,
    mean_score: 0.2,
    groups: [
      { share_from: 0, share_to: 0.5, rows: 50, positives: 18, rate: 0.36, mean_score: 0.35, captured: 0.9, lift: 1.8 },
      { share_from: 0.5, share_to: 1, rows: 50, positives: 2, rate: 0.04, mean_score: 0.05, captured: 1, lift: 0.2 },
    ],
    ...over,
  };
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <GainsSummary runId="r1" trialId="t1" />
    </QueryClientProvider>,
  );
}

describe('GainsSummary', () => {
  it('says in words how many cases the top rows reach and how much better than random', async () => {
    vi.mocked(runsApi.trialGains).mockResolvedValue(gains());
    mount();
    expect(await screen.findByText(/top 50% of rows .* reaches 90% of all "churn" cases: 1.8 times/)).toBeInTheDocument();
    expect(screen.getByText(/match what happens: off by 2 points/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'About Gains and lift' })).toBeInTheDocument();
  });

  it('warns when the probabilities are off and names the recent period', async () => {
    vi.mocked(runsApi.trialGains).mockResolvedValue(
      gains({
        calibration_gap: 0.12,
        holdout_period: { column: 'day', test_from: '2025-10-01', test_to: '2025-12-31' },
      }),
    );
    mount();
    expect(await screen.findByText(/off by 12 points on average\. Rank rows/)).toBeInTheDocument();
    expect(screen.getByText(/most recent rows \(2025-10-01 to 2025-12-31\)/)).toBeInTheDocument();
  });
});
