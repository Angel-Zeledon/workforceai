import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { QueuePanel } from './QueueAdmin';

const queues = vi.fn();
const workers = vi.fn();
const system = vi.fn();

vi.mock('@/api/endpoints', () => ({
  queueAdminApi: { queues: () => queues(), workers: () => workers(), system: () => system() },
}));

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <QueuePanel />
    </QueryClientProvider>,
  );
}

describe('<QueuePanel>', () => {
  it('gives each failing section its own error card', async () => {
    queues.mockRejectedValue(new Error('x'));
    workers.mockRejectedValue(new Error('x'));
    system.mockRejectedValue(new Error('x'));
    mount();
    expect(await screen.findByText("Couldn't load the queues.")).toBeInTheDocument();
    expect(await screen.findByText("Couldn't load the workers.")).toBeInTheDocument();
    expect(await screen.findByText("Couldn't load the system capabilities.")).toBeInTheDocument();
    expect(screen.getAllByRole('alert')).toHaveLength(3);
  });

  it('labels the raw redis and gpu diagnostics as detail', async () => {
    queues.mockResolvedValue({ queues: [], as_of: '' });
    workers.mockResolvedValue({ workers: [] });
    system.mockResolvedValue({
      runs_backend: 'redis',
      redis: { healthy: false, error: 'ConnectionError: refused' },
      gpu: { available: false, count: 0, devices: [], source: 'none', error: 'no driver' },
      worker_queues: ['default'],
    });
    mount();
    expect(await screen.findByText('Detail: ConnectionError: refused')).toBeInTheDocument();
    expect(screen.getByText('Detail: no driver')).toBeInTheDocument();
  });
});
