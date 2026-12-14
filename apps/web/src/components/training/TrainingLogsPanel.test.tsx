import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import type { TrainingLogs } from '@/api/training';
import { TrainingLogsPanel } from './TrainingLogsPanel';

const logsMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingJobsApi: { logs: (id: string, after: number, limit: number) => logsMock(id, after, limit) },
}));

const AT = '2026-12-01T10:00:00Z';

beforeEach(() => {
  logsMock.mockReset();
});

describe('<TrainingLogsPanel>', () => {
  it('polls with the cursor, appends new lines and stops when the job is done', async () => {
    const pages: TrainingLogs[] = [
      { lines: [{ seq: 1, node: 0, stream: 'stdout', text: 'epoch 1 loss 0.9', at: AT }], next: 1, done: false },
      { lines: [], next: 1, done: false },
      {
        lines: [
          { seq: 2, node: 1, stream: 'stderr', text: 'warning: slow disk', at: AT },
          { seq: 3, node: 0, stream: 'system', text: 'exit code 0', at: AT },
        ],
        next: 3,
        done: true,
      },
    ];
    pages.forEach((p) => logsMock.mockResolvedValueOnce(p));
    render(<TrainingLogsPanel jobId="j1" intervalMs={25} />);

    expect(await screen.findByText('epoch 1 loss 0.9')).toBeInTheDocument();
    expect(screen.getByText('Live')).toBeInTheDocument();
    expect(await screen.findByText('warning: slow disk')).toBeInTheDocument();
    expect(screen.getByText('exit code 0')).toBeInTheDocument();
    expect(await screen.findByText('Complete')).toBeInTheDocument();
    // The first line is still there: new pages are appended, not swapped in.
    expect(screen.getByText('epoch 1 loss 0.9')).toBeInTheDocument();
    // Streams other than plain output carry a text tag, not colour alone.
    expect(screen.getByText('error')).toBeInTheDocument();
    expect(screen.getByText('system')).toBeInTheDocument();

    expect(logsMock.mock.calls.map((c) => c.slice(0, 2))).toEqual([
      ['j1', 0],
      ['j1', 1],
      ['j1', 1],
    ]);
    await new Promise((r) => setTimeout(r, 100));
    expect(logsMock).toHaveBeenCalledTimes(3);
  });

  it('keeps polling after a failed call and says it failed', async () => {
    logsMock
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValueOnce({ lines: [{ seq: 1, node: 0, stream: 'stdout', text: 'back', at: AT }], next: 1, done: true });
    render(<TrainingLogsPanel jobId="j2" intervalMs={150} />); // long enough to see the alert before the retry clears it
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(await screen.findByText('back')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('shows that there is no output yet', async () => {
    logsMock.mockResolvedValue({ lines: [], next: 0, done: true });
    render(<TrainingLogsPanel jobId="j3" intervalMs={5} />);
    expect(screen.getByText('No output yet.')).toBeInTheDocument();
    expect(await screen.findByText('Complete')).toBeInTheDocument();
  });
});
