import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { RunDiff } from '@/api/runInsights';
import { RunDiffPanel } from './RunDiffPanel';
import { diffValue, signed, visibleAreas } from './rundiff.helpers';

const diff: RunDiff = {
  run_id: 'r1',
  other_run_id: 'r2',
  hyperparameters: { added: [], removed: [], changed: [{ key: 'max_depth', old: 3, new: 8 }], count: 1 },
  config: { added: [], removed: [], changed: [], count: 0 },
  features: { added: ['tenure'], removed: ['zip'], type_settings: { added: [], removed: [], changed: [], count: 0 }, column_list_available: true, count: 2 },
  dataset: {
    source_changed: false,
    version_changed: true,
    rows: { old: 1000, new: 1500, delta: 500, relative: 0.5 },
    null_rate: null,
    columns: [],
    stats_available: true,
    changed: true,
  },
  seed: { old: 1, new: 1, changed: false },
  metric: { metric: 'Accuracy', available: true, old: 0.8, new: 0.85, delta: 0.05, relative: 0.0625, direction: 'improved', lower_is_better: false },
  impact: [
    { area: 'dataset', summary: 'Rows went from 1000 to 1500.', rank: 1, metric_direction: 'improved' },
    { area: 'features', summary: '1 feature(s) added, 1 removed.', rank: 2 },
    { area: 'hyperparameters', summary: '1 hyperparameter(s) differ.', rank: 3 },
  ],
  impact_is_heuristic: true,
  impact_note: 'Heuristic ordering',
  identical: false,
};

const diffMock = vi.fn(async (..._a: string[]) => diff);
vi.mock('@/api/runInsights', () => ({
  runInsightsApi: { diff: (a: string, b: string) => diffMock(a, b) },
}));
vi.mock('@/api/endpoints', () => ({
  runsApi: {
    listForExperiment: async () => [
      { id: 'r1', status: 'succeeded', created_at: '2026-12-01T10:00:00Z', started_at: null },
      { id: 'r2abcdef', status: 'succeeded', created_at: '2026-12-02T10:00:00Z', started_at: null },
    ],
  },
}));

describe('RunDiffPanel', () => {
  it('picks another run of the experiment and shows what changed and how the metric moved', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RunDiffPanel runId="r1" experimentId="e1" />
      </QueryClientProvider>,
    );
    await screen.findByRole('option', { name: /r2abcd/ });
    const select = await screen.findByLabelText('Compare with');
    await userEvent.selectOptions(select, 'r2abcdef');
    await waitFor(() => expect(screen.getByTestId('run-diff-body')).toBeTruthy());
    expect(diffMock).toHaveBeenCalledWith('r1', 'r2abcdef');
    expect(screen.getByText('Better')).toBeTruthy();
    expect(screen.getByText('+0.05')).toBeTruthy();
    // The heuristic order is said out loud, not presented as a cause.
    expect(screen.getByText(/rule of thumb/i)).toBeTruthy();
    expect(screen.getByText('max_depth')).toBeTruthy();
    expect(screen.getByText('tenure')).toBeTruthy();
  });

  it('swapping flips base and other in the request', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RunDiffPanel runId="r1" experimentId="e1" defaultOtherId="r2abcdef" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(diffMock).toHaveBeenCalledWith('r1', 'r2abcdef'));
    await userEvent.click(screen.getByRole('button', { name: /swap base and other/i }));
    await waitFor(() => expect(diffMock).toHaveBeenCalledWith('r2abcdef', 'r1'));
  });
});

describe('run diff helpers', () => {
  it('formats values and signed deltas', () => {
    expect(diffValue(null)).toBe('—');
    expect(diffValue({ a: 1 })).toBe('{"a":1}');
    expect(diffValue(true)).toBe('true');
    expect(signed(0.05)).toBe('+0.05');
    expect(signed(-0.004)).toBe('-0.004');
    expect(signed(0)).toBe('0');
  });
  it('shows the changed areas in the order of the impact ranking', () => {
    expect(visibleAreas(diff)).toEqual(['dataset', 'features', 'hyperparameters']);
    expect(visibleAreas({ ...diff, impact: [], dataset: { ...diff.dataset, changed: false }, features: { ...diff.features, count: 0 }, hyperparameters: { ...diff.hyperparameters, count: 0 } })).toEqual([]);
  });
});
