import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import type { TrainingJobNode, TrainingLogs } from '@/api/training';
import { NodeLogFilter } from './NodeLogFilter';
import { TrainingLogsPanel } from './TrainingLogsPanel';

const AT = '2026-12-01T10:00:00Z';
const page: TrainingLogs = {
  lines: [
    { seq: 1, node: 0, stream: 'stdout', text: 'from node zero', at: AT },
    { seq: 2, node: 1, stream: 'stdout', text: 'from node one', at: AT },
  ],
  next: 2,
  done: true,
};
vi.mock('@/api/training', async (orig) => ({
  ...(await orig<typeof import('@/api/training')>()),
  trainingJobsApi: { logs: async () => page },
}));

const node = (rank: number, status: string, agent: string): TrainingJobNode =>
  ({ rank, job_id: `j${rank}`, agent_id: `a${rank}`, agent_name: agent, status, started_at: null, finished_at: null, exit_code: null }) as TrainingJobNode;

function Harness({ nodes }: { nodes: TrainingJobNode[] }) {
  const [n, setN] = useState<number | null>(null);
  return (
    <>
      <NodeLogFilter nodes={nodes} value={n} onChange={setN} />
      <TrainingLogsPanel jobId="j" intervalMs={20} node={n} />
    </>
  );
}

describe('NodeLogFilter', () => {
  it('narrows the interleaved log to one node and back', async () => {
    render(<Harness nodes={[node(0, 'running', 'gpu-a'), node(1, 'failed', 'gpu-b')]} />);
    expect(await screen.findByText('from node zero')).toBeTruthy();
    expect(screen.getByText('from node one')).toBeTruthy();

    await userEvent.click(screen.getByRole('button', { name: /Node 1 · gpu-b · failed/ }));
    await waitFor(() => expect(screen.queryByText('from node zero')).toBeNull());
    expect(screen.getByText('from node one')).toBeTruthy();

    await userEvent.click(screen.getByRole('button', { name: 'All nodes' }));
    expect(await screen.findByText('from node zero')).toBeTruthy();
  });

  it('is not shown for a single node', () => {
    const { container } = render(<NodeLogFilter nodes={[node(0, 'running', 'x')]} value={null} onChange={() => undefined} />);
    expect(container.firstChild).toBeNull();
  });
});
