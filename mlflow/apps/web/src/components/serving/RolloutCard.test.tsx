import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Rollout } from '@/api/types';
import { RolloutCard } from './RolloutCard';

const startMock = vi.fn();
const actionMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  servingApi: {
    startRollout: (id: string, body: unknown) => startMock(id, body),
    rolloutAction: (id: string, action: string) => actionMock(id, action),
  },
  challengersApi: {
    list: () =>
      Promise.resolve({
        champion: null,
        items: [
          {
            id: 'c-1',
            deployment_id: 'd-1',
            pipeline_id: 'p-new',
            registered_model_version_id: null,
            label: 'New features',
            mode: 'shadow',
            split_percent: 0,
            former_champion: false,
            dropped_count: 0,
            created_at: '2026-12-01T00:00:00Z',
            model: null,
          },
          {
            id: 'c-old',
            deployment_id: 'd-1',
            pipeline_id: 'p-old',
            registered_model_version_id: null,
            label: 'Previous model',
            mode: 'shadow',
            split_percent: 0,
            former_champion: true,
            dropped_count: 0,
            created_at: '2026-11-01T00:00:00Z',
            model: null,
          },
        ],
        limits: {},
      }),
  },
}));

function rollout(over: Partial<Rollout> = {}): Rollout {
  return {
    id: 'ro-1',
    deployment_id: 'd-1',
    challenger_id: 'c-1',
    challenger_pipeline_id: 'p-new',
    champion_pipeline_id: 'p-champ',
    strategy: 'canary',
    steps: [10, 25, 50],
    step_index: 1,
    current_percent: 25,
    step_seconds: 600,
    step_started_at: '2026-12-08T10:00:00Z',
    state: 'running',
    guard: { max_error_rate: 0.05, max_p95_ms: 800, min_requests: 50 },
    last_check: { requests: 120, error_rate: 0.01, p95_ms: 300, at: '2026-12-08T10:05:00Z' },
    reason: null,
    history: [{ at: '2026-12-08T09:50:00Z', event: 'started', percent: 10 }],
    created_by: null,
    created_at: '2026-12-08T09:50:00Z',
    finished_at: null,
    ...over,
  };
}

function mount(r: Rollout | null, onChanged = vi.fn(), isAdmin = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <RolloutCard deploymentId="d-1" rollout={r} canWrite isAdmin={isAdmin} onChanged={onChanged} />
      </QueryClientProvider>
    </MemoryRouter>,
  );
  return onChanged;
}

beforeEach(() => {
  startMock.mockReset();
  actionMock.mockReset();
});

// The challengers load after the box renders: wait until c-1 is an option.
const pickable = (select: HTMLElement) =>
  waitFor(() => expect(select.querySelector('option[value="c-1"]')).not.toBeNull());

describe('RolloutCard', () => {
  it('starts a canary rollout with steps, step time and guard', async () => {
    startMock.mockResolvedValue(rollout());
    const user = userEvent.setup();
    const onChanged = mount(null);
    const select = await screen.findByLabelText('Challenger');
    // Former champions are not offered.
    expect(screen.queryByRole('option', { name: 'Previous model' })).not.toBeInTheDocument();
    await pickable(select);
    await user.selectOptions(select, 'c-1');
    const steps = screen.getByLabelText('Traffic steps (%)');
    await user.clear(steps);
    await user.type(steps, '5, 20, 60');
    const minutes = screen.getByLabelText('Minutes per step');
    await user.clear(minutes);
    await user.type(minutes, '15');
    await user.type(screen.getByLabelText('Highest error rate (%)'), '3');
    await user.type(screen.getByLabelText('Highest p95 (ms)'), '900');
    await user.click(screen.getByRole('button', { name: 'Start rollout' }));
    await waitFor(() =>
      expect(startMock).toHaveBeenCalledWith('d-1', {
        challenger_id: 'c-1',
        strategy: 'canary',
        step_seconds: 900,
        steps: [5, 20, 60],
        guard: { max_error_rate: 0.03, max_p95_ms: 900 },
      }),
    );
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it('sends no steps for blue/green and refuses steps that do not ascend', async () => {
    startMock.mockResolvedValue(rollout({ strategy: 'blue_green' }));
    const user = userEvent.setup();
    mount(null);
    const select = await screen.findByLabelText('Challenger');
    await pickable(select);
    await user.selectOptions(select, 'c-1');
    const steps = screen.getByLabelText('Traffic steps (%)');
    await user.clear(steps);
    await user.type(steps, '50, 20');
    expect(screen.getByRole('button', { name: 'Start rollout' })).toBeDisabled();
    await user.click(screen.getByRole('radio', { name: 'Blue/green' }));
    expect(screen.queryByLabelText('Traffic steps (%)')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Start rollout' }));
    await waitFor(() =>
      expect(startMock).toHaveBeenCalledWith('d-1', {
        challenger_id: 'c-1',
        strategy: 'blue_green',
        step_seconds: 600,
      }),
    );
  });

  it('shows progress of an active rollout and posts the actions', async () => {
    actionMock.mockResolvedValue(rollout({ state: 'paused' }));
    const user = userEvent.setup();
    mount(rollout());
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '25');
    expect(screen.getByText(/Step 2 of 3/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(actionMock).toHaveBeenCalledWith('ro-1', 'pause'));
    await user.click(screen.getByRole('button', { name: 'Next step now' }));
    await waitFor(() => expect(actionMock).toHaveBeenCalledWith('ro-1', 'advance'));
    await user.click(screen.getByRole('button', { name: 'Roll back' }));
    await waitFor(() => expect(actionMock).toHaveBeenCalledWith('ro-1', 'rollback'));
  });

  it('offers resume on a paused rollout and hides advance for non-admins', async () => {
    actionMock.mockResolvedValue(rollout());
    const user = userEvent.setup();
    mount(rollout({ state: 'paused' }), vi.fn(), false);
    expect(screen.queryByRole('button', { name: 'Next step now' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Resume' }));
    await waitFor(() => expect(actionMock).toHaveBeenCalledWith('ro-1', 'resume'));
  });

  it('explains why a finished rollout was rolled back', () => {
    mount(rollout({ state: 'rolled_back', reason: 'latency_above_guard', finished_at: '2026-12-08T11:00:00Z' }));
    expect(screen.getByText('Rolled back: p95 latency went above the guard.')).toBeInTheDocument();
  });
});
