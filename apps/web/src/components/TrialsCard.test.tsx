import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', () => ({
  runsApi: { trials: vi.fn(), get: vi.fn(), ensembleOptions: vi.fn() },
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

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(describeApi.models).mockResolvedValue([] as never);
});

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <TrialsCard runId="r1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('TrialsCard ensemble options', () => {
  const items = [
    trial('lr', { rank: 1, metrics: { Accuracy: 0.9 } }),
    trial('rf', { rank: 2, metrics: { Accuracy: 0.8 } }),
    trial('ens', { model_id: 'blend', rank: 3, metrics: { Accuracy: 0.85 } }),
  ];

  it('disables Blend / Stack and shows the reason when the run is unsupported', async () => {
    vi.mocked(runsApi.get).mockResolvedValue({
      id: 'r1',
      status: 'succeeded',
      snapshot: { task: 'classification' },
    } as never);
    vi.mocked(runsApi.trials).mockResolvedValue({ run_id: 'r1', items } as never);
    vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
      supported: false,
      reason: 'Scored without cross-validation.',
      trials: [],
    } as never);
    renderCard();
    expect(await screen.findByText('Scored without cross-validation.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Blend models' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Stack models' })).toBeDisabled();
  });

  it('keeps trials the server refuses out of the selection', async () => {
    vi.mocked(runsApi.get).mockResolvedValue({
      id: 'r1',
      status: 'succeeded',
      snapshot: { task: 'classification' },
    } as never);
    vi.mocked(runsApi.trials).mockResolvedValue({ run_id: 'r1', items } as never);
    vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
      supported: true,
      reason: null,
      trials: [
        { id: 'lr', eligible: true, reason: null },
        { id: 'rf', eligible: true, reason: null },
        { id: 'ens', eligible: false, reason: 'Ensembles cannot be nested.' },
      ],
    } as never);
    renderCard();
    await waitFor(() => expect(screen.getByLabelText('Select blend')).toBeDisabled());
    expect(screen.getByLabelText('Select blend')).toHaveAttribute(
      'title',
      'Ensembles cannot be nested.',
    );
    expect(screen.getByLabelText('Select lr')).not.toBeDisabled();
    expect(screen.getByRole('button', { name: 'Blend models' })).not.toBeDisabled();
  });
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
