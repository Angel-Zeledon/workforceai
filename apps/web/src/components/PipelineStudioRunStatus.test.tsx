/**
 * The interval-lifecycle contract for the Pipeline Studio's live
 * execution strip. Everything here runs on fake timers, because the
 * properties under test are about *when* (and when not) a poll fires.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PipelineStudioRunStatus } from './PipelineStudioRunStatus';

const getRunMock = vi.fn();
const trialsMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  autofeApi: {},
  runsApi: {
    get: (id: string) => getRunMock(id),
    trials: (id: string) => trialsMock(id),
  },
}));

function run(status: string, error: string | null = null) {
  return {
    id: 'run-1',
    experiment_id: 'exp-1',
    project_id: 'proj-1',
    workspace_id: 'ws-1',
    status,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    error,
    leaderboard: null,
    metrics_summary: null,
    snapshot: null,
    created_at: new Date().toISOString(),
    created_by: 'u',
  };
}

function trial(
  id: string,
  model_id: string,
  status: string,
  extra: { error?: string | null; metrics?: Record<string, number> } = {},
) {
  return {
    id,
    run_id: 'run-1',
    model_id,
    name: null,
    rank: null,
    metrics: extra.metrics ?? {},
    is_best: false,
    status,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    error: extra.error ?? null,
    fitted_pipeline_id: null,
    has_artifact: false,
    size_bytes: null,
    kind: 'compare',
    parent_trial_ids: [],
    created_at: null,
  };
}

function renderPanel() {
  const qc = new QueryClient({
    defaultOptions: {
      // gcTime: Infinity keeps React Query from parking a garbage-collection
      // timeout per query, so `vi.getTimerCount()` measures exactly what this
      // suite cares about: the poll intervals.
      queries: { retry: false, gcTime: Infinity },
    },
  });
  const utils = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PipelineStudioRunStatus runId="run-1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...utils, qc };
}

/** Advance fake time and flush the promises each tick kicks off. */
async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

// Longest poll cadence in the component tree is the 2s run poll; the
// slack keeps assertions off the exact interval boundary.
const ONE_CYCLE = 2500;

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  getRunMock.mockResolvedValue(run('running'));
  trialsMock.mockResolvedValue({ run_id: 'run-1', items: [] });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('<PipelineStudioRunStatus>', () => {
  it('renders each trial’s status and re-renders it as the poll returns new states', async () => {
    trialsMock.mockResolvedValue({
      run_id: 'run-1',
      items: [trial('t1', 'lr', 'queued'), trial('t2', 'rf', 'queued')],
    });
    renderPanel();
    await tick();

    expect(screen.getAllByText('waiting')).toHaveLength(2);
    expect(screen.getByText('running')).toBeInTheDocument(); // run status pill

    // → one starts training
    trialsMock.mockResolvedValue({
      run_id: 'run-1',
      items: [trial('t1', 'lr', 'running'), trial('t2', 'rf', 'queued')],
    });
    await tick(ONE_CYCLE);
    expect(screen.getByText('training…')).toBeInTheDocument();
    expect(screen.getByText('waiting')).toBeInTheDocument();

    // → both finish, run goes terminal
    getRunMock.mockResolvedValue(run('succeeded'));
    trialsMock.mockResolvedValue({
      run_id: 'run-1',
      items: [
        trial('t1', 'lr', 'succeeded', { metrics: { Accuracy: 0.91 } }),
        trial('t2', 'rf', 'failed', { error: 'ValueError: y contains NaN' }),
      ],
    });
    await tick(ONE_CYCLE);
    expect(screen.getByText('Accuracy 0.910')).toBeInTheDocument();
    expect(screen.getByText('succeeded')).toBeInTheDocument();
  });

  it('surfaces a failed trial’s error text', async () => {
    getRunMock.mockResolvedValue(run('failed'));
    trialsMock.mockResolvedValue({
      run_id: 'run-1',
      items: [trial('t1', 'lr', 'failed', { error: 'ValueError: y contains NaN' })],
    });
    renderPanel();
    await tick();

    expect(screen.getByText('1 trial failed')).toBeInTheDocument();
    expect(screen.getByText('ValueError: y contains NaN')).toBeInTheDocument();
  });

  it('surfaces the run-level error when the run dies before any trial exists', async () => {
    getRunMock.mockResolvedValue(run('failed', 'DataError: target column missing'));
    trialsMock.mockResolvedValue({ run_id: 'run-1', items: [] });
    renderPanel();
    await tick();

    expect(screen.getByText('DataError: target column missing')).toBeInTheDocument();
  });

  it('keeps polling while the run is in flight', async () => {
    trialsMock.mockResolvedValue({ run_id: 'run-1', items: [trial('t1', 'lr', 'running')] });
    renderPanel();
    await tick();

    const runCalls = getRunMock.mock.calls.length;
    const trialCalls = trialsMock.mock.calls.length;
    await tick(ONE_CYCLE * 3);

    expect(getRunMock.mock.calls.length).toBeGreaterThan(runCalls);
    expect(trialsMock.mock.calls.length).toBeGreaterThan(trialCalls);
  });

  it('stops polling once the run and every trial are terminal', async () => {
    getRunMock.mockResolvedValue(run('succeeded'));
    trialsMock.mockResolvedValue({
      run_id: 'run-1',
      items: [trial('t1', 'lr', 'succeeded'), trial('t2', 'rf', 'failed')],
    });
    renderPanel();
    await tick();

    const runCalls = getRunMock.mock.calls.length;
    const trialCalls = trialsMock.mock.calls.length;
    await tick(60_000);

    expect(getRunMock).toHaveBeenCalledTimes(runCalls);
    expect(trialsMock).toHaveBeenCalledTimes(trialCalls);
  });

  it('stops polling for trials when a terminal run never produced one', async () => {
    // Regression guard: <WorkerLoadCard>'s "no trials yet, keep waiting"
    // branch used to poll forever for a run that failed during setup.
    getRunMock.mockResolvedValue(run('failed', 'boom'));
    trialsMock.mockResolvedValue({ run_id: 'run-1', items: [] });
    renderPanel();
    await tick();

    const trialCalls = trialsMock.mock.calls.length;
    await tick(60_000);

    expect(trialsMock).toHaveBeenCalledTimes(trialCalls);
  });

  it('clears every interval on unmount — no polling survives the component', async () => {
    trialsMock.mockResolvedValue({ run_id: 'run-1', items: [trial('t1', 'lr', 'running')] });

    const baselineTimers = vi.getTimerCount();
    const { unmount } = renderPanel();
    await tick(ONE_CYCLE);

    // Both pollers are genuinely armed at this point…
    expect(vi.getTimerCount()).toBeGreaterThan(baselineTimers);
    const runCalls = getRunMock.mock.calls.length;
    const trialCalls = trialsMock.mock.calls.length;
    expect(runCalls).toBeGreaterThan(1);
    expect(trialCalls).toBeGreaterThan(1);

    unmount();

    // …and gone the instant the component leaves the tree.
    expect(vi.getTimerCount()).toBe(baselineTimers);
    await tick(60_000);
    expect(getRunMock).toHaveBeenCalledTimes(runCalls);
    expect(trialsMock).toHaveBeenCalledTimes(trialCalls);
  });
});
