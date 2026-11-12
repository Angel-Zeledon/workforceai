import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', () => ({
  runsApi: { trials: vi.fn(), get: vi.fn() },
  describeApi: { models: vi.fn() },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));
vi.mock('@/components/TrialActionDialog', () => ({
  BlendDialog: () => null,
  StackDialog: () => null,
}));

import { describeApi, runsApi } from '@/api/endpoints';
import { TrialsCard } from './TrialsCard';

const trial = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1',
  model_id: id,
  name: id,
  rank: null,
  metrics: { Accuracy: 0.5 },
  is_best: false,
  is_baseline: false,
  status: 'succeeded',
  fitted_pipeline_id: null,
  has_artifact: true,
  kind: 'compare',
  ...over,
});

describe('TrialsCard baseline row', () => {
  it('labels the baseline and keeps it out of blend/stack selection', async () => {
    vi.mocked(runsApi.get).mockResolvedValue({
      id: 'r1',
      snapshot: { task: 'classification' },
    } as never);
    vi.mocked(describeApi.models).mockResolvedValue([] as never);
    vi.mocked(runsApi.trials).mockResolvedValue({
      run_id: 'r1',
      items: [
        trial('base', { model_id: 'dummy', is_baseline: true, metrics: { Accuracy: 0.95 } }),
        trial('lr', { rank: 1, is_best: true, metrics: { Accuracy: 0.9 } }),
      ],
    } as never);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <TrialsCard runId="r1" />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByText('Baseline')).toBeInTheDocument();
    expect(screen.getByLabelText('Select dummy')).toBeDisabled();
    expect(screen.getByLabelText('Select lr')).not.toBeDisabled();
  });
});
