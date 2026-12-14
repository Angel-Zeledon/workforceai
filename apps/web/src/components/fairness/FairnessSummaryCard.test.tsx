import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { FairnessSummaryCard } from './FairnessSummaryCard';
import { ChecksHistory } from './FairnessMonitorCard';

const summary = vi.fn();
const checks = vi.fn();
const save = vi.fn();
vi.mock('@/api/trialInsights', () => ({
  trialInsightsApi: {
    fairnessSummary: (...a: unknown[]) => summary(...a),
    fairnessChecks: (...a: unknown[]) => checks(...a),
  },
}));
vi.mock('@/api/downloads', () => ({ saveBlob: (...a: unknown[]) => save(...a) }));
vi.mock('@/api/endpoints', () => ({ deploymentsApi: {}, fairnessMonitorApi: {} }));

function wrap(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>);
}

describe('FairnessSummaryCard', () => {
  it('shows the statuses per attribute and downloads the JSON', async () => {
    const user = userEvent.setup();
    summary.mockResolvedValue({
      schema: 'mymlflow.fairness.summary',
      schema_version: 1,
      generated_at: '2026-12-14T10:00:00Z',
      model: { trial_id: 't1', run_id: 'r1', task: 'classification', target: 'y' },
      status: 'flag',
      assessments: {
        group_parity: { attributes: [{ column: 'sex', overall: 'review' }] },
        decision_level: { attributes: [{ column: 'age', status: 'flag', min_air: 0.7, flags: [{}] }] },
        monitoring: { latest_check_at: null, status: 'ok', checks_stored: 3, history: [{ at: null, status: 'ok', n_flags: 0 }] },
      },
      flags: [],
      advisory: ['review_cutoff'],
      limitations: ['screening_not_legal_determination'],
    });
    wrap(<FairnessSummaryCard runId="r1" trialId="t1" />);
    expect(await screen.findByText('sex')).toBeInTheDocument();
    expect(screen.getByText('age')).toBeInTheDocument();
    expect(screen.getByText(/lowest ratio 0.7/)).toBeInTheDocument();
    expect(screen.getByText(/3 checks stored/)).toBeInTheDocument();
    expect(screen.getByText('Review the cut-off.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Download JSON' }));
    expect(save).toHaveBeenCalled();
  });
});

describe('ChecksHistory', () => {
  it('lists checks and loads more', async () => {
    const user = userEvent.setup();
    const row = (id: string) => ({ id, deployment_id: 'd1', source: 'schedule', status: 'ok', rows_scored: 100, flags: [], new_flags: [], created_at: '2026-12-01T10:00:00Z' });
    checks
      .mockResolvedValueOnce({ items: Array.from({ length: 10 }, (_, i) => row(`c${i}`)), total: 12 })
      .mockResolvedValueOnce({ items: [row('c10'), row('c11')], total: 12 });
    wrap(<ChecksHistory deploymentId="d1" refreshKey="" />);
    expect(await screen.findAllByText('Flags: 0')).toHaveLength(10);
    await user.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findAllByText('Flags: 0')).toHaveLength(12);
    expect(checks).toHaveBeenLastCalledWith('d1', 10, 10);
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
  });
});
