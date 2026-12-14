import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  predSinkApi: { health: vi.fn() },
}));

import { predSinkApi } from '@/api/endpoints';
import type { DeploymentHealth } from '@/api/predSinkTypes';
import { ModelHealthCard } from '@/components/deploy/ModelHealthCard';
import { formatMeasure } from '@/components/deploy/predSink.helpers';

const health: DeploymentHealth = {
  deployment_id: 'd1',
  days: 30,
  columns: [],
  rows: [
    { date: '2026-12-12', day: '12-12', requests: 0, rows_scored: 0, errors: 0, error_rate: null, latency_p50_ms: null, latency_p95_ms: null, drift_score: null, drift_status: null, cost: null, currency: 'USD', outcomes: 0, outcome_positive_rate: null },
    { date: '2026-12-13', day: '12-13', requests: 3, rows_scored: 15, errors: 1, error_rate: 0.3333, latency_p50_ms: 10, latency_p95_ms: 19.5, drift_score: 0.31, drift_status: 'moderate', cost: 1.5, currency: 'USD', outcomes: 2, outcome_positive_rate: 0.5 },
  ],
  kpis: {
    volume: 15, requests: 3, errors: 1, error_rate: 0.3333, latency_p50: 10, latency_p95: 19.5, drift_score: 0.31,
    drift_status: 'moderate', cost: 1.5, outcomes: 2, outcome_positive_rate: 0.5,
  },
};

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ModelHealthCard deploymentId="d1" />
    </QueryClientProvider>,
  );
}

describe('ModelHealthCard', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(predSinkApi.health).mockResolvedValue(health);
  });

  it('shows the headline numbers and only the days with traffic', async () => {
    setup();
    const kpis = await screen.findByTestId('health-kpis');
    expect(within(kpis).getByText('moderate')).toBeInTheDocument();
    expect(within(kpis).getByText('15')).toBeInTheDocument();
    expect(within(kpis).getByText('33.3%')).toBeInTheDocument();
    expect(screen.getByText('2026-12-13')).toBeInTheDocument();
    expect(screen.queryByText('2026-12-12')).not.toBeInTheDocument();
  });

  it('asks again when the period changes', async () => {
    setup();
    const user = userEvent.setup();
    await screen.findByTestId('health-kpis');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Period' }), '90');
    await waitFor(() => expect(predSinkApi.health).toHaveBeenLastCalledWith('d1', 90));
  });

  it('says when there is no traffic yet', async () => {
    vi.mocked(predSinkApi.health).mockResolvedValue({ ...health, rows: [health.rows[0]!] });
    setup();
    expect(await screen.findByText('No traffic in this period yet.')).toBeInTheDocument();
  });
});

describe('formatMeasure', () => {
  it('formats rates, latencies and text', () => {
    expect(formatMeasure('error_rate', 0.0123, 'en')).toBe('1.2%');
    expect(formatMeasure('latency_p95', 19.54, 'en')).toBe('19.5 ms');
    expect(formatMeasure('drift_status', 'mild', 'en')).toBe('mild');
    expect(formatMeasure('cost', null, 'en')).toBe('-');
    expect(formatMeasure('volume', 12345, 'en')).toBe('12,345');
  });
});
