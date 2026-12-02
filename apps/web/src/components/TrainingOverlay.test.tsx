import { afterEach, describe, expect, it, vi } from 'vitest';
import { StrictMode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TrainingOverlay } from './TrainingOverlay';
import { TrainingChip } from './TrainingChip';

const getRun = vi.fn();
const trials = vi.fn();
const cancelRun = vi.fn();
vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: (id: string) => getRun(id),
    trials: (id: string) => trials(id),
    cancel: (id: string) => cancelRun(id),
  },
}));

const navSpy = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => {
      const real = actual.useNavigate();
      return (to: string, opts?: unknown) => {
        navSpy(to, opts);
        real(to as never);
      };
    },
  };
});

function mount(
  props: Partial<{ onBackground: () => void; onBackToAlgorithms: () => void }> = {},
  strict = false,
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const ui = (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/x']}>
        <Routes>
          <Route
            path="/x"
            element={
              <TrainingOverlay
                runId="r1"
                onBackground={props.onBackground ?? (() => {})}
                onBackToAlgorithms={props.onBackToAlgorithms ?? (() => {})}
              />
            }
          />
          <Route path="/runs/:id" element={<p>results page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
  return render(strict ? <StrictMode>{ui}</StrictMode> : ui);
}

const tr = (
  model_id: string,
  status: string,
  duration_ms: number | null,
  is_baseline = false,
  error: string | null = null,
) => ({ id: model_id, model_id, status, duration_ms, is_baseline, error });

afterEach(() => vi.clearAllMocks());

describe('TrainingOverlay', () => {
  it('shows k of N, model and ETA from the API, and announces it politely', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({
      items: [
        tr('dummy', 'succeeded', 100, true),
        tr('lr', 'succeeded', 60000),
        tr('rf', 'running', null),
        tr('knn', 'queued', null),
      ],
    });
    mount();
    expect(await screen.findByText(/About 2 min left/)).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50');
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent('Training algorithm 2 of 3: rf'),
    );
    expect(navSpy).not.toHaveBeenCalled();
  });

  it('shows estimating text before any finish', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'running', null)] });
    mount();
    expect(await screen.findByText(/Estimating time left/)).toBeInTheDocument();
  });

  it('navigates to results exactly once (StrictMode) with replace', async () => {
    getRun.mockResolvedValue({ status: 'succeeded', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'succeeded', 10)] });
    mount({}, true);
    expect(await screen.findByText('results page')).toBeInTheDocument();
    expect(navSpy).toHaveBeenCalledTimes(1);
    expect(navSpy).toHaveBeenCalledWith('/runs/r1?tab=leaderboard', { replace: true });
  });

  it('on failure shows run error, first trial error, focuses heading, and Back works', async () => {
    getRun.mockResolvedValue({ status: 'failed', error: 'boom' });
    trials.mockResolvedValue({ items: [tr('rf', 'failed', null, false, 'ValueError: NaN')] });
    const back = vi.fn();
    mount({ onBackToAlgorithms: back });
    expect(await screen.findByText('boom')).toBeInTheDocument();
    expect(screen.getByText('ValueError: NaN')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /view run log/i })).toHaveAttribute('href', '/runs/r1?tab=log');
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Training failed' })).toHaveFocus(),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Back to algorithms' }));
    expect(back).toHaveBeenCalledTimes(1);
    expect(navSpy).not.toHaveBeenCalled();
  });

  it('treats a cancelled run as terminal', async () => {
    getRun.mockResolvedValue({ status: 'cancelled', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'cancelled', null)] });
    mount();
    expect(await screen.findByText('The run was cancelled.')).toBeInTheDocument();
    expect(navSpy).not.toHaveBeenCalled();
  });

  it('Run in background calls the callback', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'running', null)] });
    const bg = vi.fn();
    mount({ onBackground: bg });
    fireEvent.click(await screen.findByRole('button', { name: 'Run in background' }));
    expect(bg).toHaveBeenCalledTimes(1);
  });

  it('shows a lost-contact notice when polling fails', async () => {
    getRun.mockRejectedValue(new Error('net'));
    trials.mockRejectedValue(new Error('net'));
    mount();
    expect(await screen.findByText(/Lost contact with the server/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
    // After repeated failures a manual Retry appears.
    expect(await screen.findByRole('button', { name: 'Retry' }, { timeout: 12000 })).toBeInTheDocument();
  }, 20000);
});

describe('TrainingChip', () => {
  function chip(onDismiss = () => {}, onFinished?: () => void) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <TrainingChip runId="r1" onDismiss={onDismiss} onFinished={onFinished} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it('links to the run while running', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'succeeded', 5), tr('rf', 'running', null)] });
    chip();
    expect(await screen.findByText(/2 of 2/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View' })).toHaveAttribute('href', '/runs/r1?tab=log');
  });

  it('links to results when done and can be dismissed', async () => {
    getRun.mockResolvedValue({ status: 'succeeded', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'succeeded', 5)] });
    const d = vi.fn();
    chip(d);
    expect(await screen.findByText('Training finished')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View results' })).toHaveAttribute('href', '/runs/r1?tab=leaderboard');
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(d).toHaveBeenCalled();
  });

  it('can be cancelled from the strip, asking first', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'running', null)] });
    cancelRun.mockResolvedValue({});
    chip();
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel training' }));
    expect(cancelRun).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel run' }));
    await waitFor(() => expect(cancelRun).toHaveBeenCalledWith('r1'));
  });

  it('tells once that the run finished well', async () => {
    getRun.mockResolvedValue({ status: 'succeeded', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'succeeded', 5)] });
    const finished = vi.fn();
    chip(() => {}, finished);
    await waitFor(() => expect(finished).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 50));
    expect(finished).toHaveBeenCalledTimes(1);
  });

  it('has a labelled progressbar and cancels the run only after confirming', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({ items: [tr('dummy', 'succeeded', 100, true), tr('lr', 'running', null)] });
    cancelRun.mockResolvedValue({});
    mount();
    expect(await screen.findByRole('progressbar', { name: 'Training progress' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel training' }));
    expect(cancelRun).not.toHaveBeenCalled();
    expect(screen.getByText(/Training stops now/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel run' }));
    await waitFor(() => expect(cancelRun).toHaveBeenCalledWith('r1'));
  });

  it('keeps training when the cancel confirmation is dismissed', async () => {
    getRun.mockResolvedValue({ status: 'running', error: null });
    trials.mockResolvedValue({ items: [tr('lr', 'running', null)] });
    mount();
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel training' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(cancelRun).not.toHaveBeenCalled();
  });
});
