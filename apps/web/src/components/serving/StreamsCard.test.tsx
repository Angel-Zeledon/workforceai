import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { StreamConsumer, StreamConsumerList } from '@/api/types';
import { StreamsCard } from './StreamsCard';

const listMock = vi.fn();
const createMock = vi.fn();
const startMock = vi.fn();
const stopMock = vi.fn();
const removeMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  streamConsumersApi: {
    list: (id: string) => listMock(id),
    create: (id: string, body: unknown) => createMock(id, body),
    start: (id: string) => startMock(id),
    stop: (id: string) => stopMock(id),
    remove: (id: string) => removeMock(id),
  },
}));

function consumer(over: Partial<StreamConsumer> = {}): StreamConsumer {
  return {
    id: 'sc-1',
    deployment_id: 'd-1',
    name: 'orders scorer',
    kind: 'redis_streams',
    input: 'orders:in',
    output: 'orders:out',
    group: 'scorer',
    start: 'latest',
    max_batch: 100,
    max_per_second: 50,
    hosts: 'redis.example.com:6380',
    has_secret: true,
    enabled: true,
    state: 'running',
    processed_messages: 4200,
    processed_rows: 4300,
    error_count: 3,
    last_error: null,
    last_message_at: '2026-12-08T10:00:00Z',
    created_at: '2026-12-01T00:00:00Z',
    ...over,
  };
}

function list(items: StreamConsumer[], max = 2): StreamConsumerList {
  return {
    items,
    limits: { max_stream_consumers: max, consumers: items.length },
    platform_available: true,
    kafka_available: true,
  };
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <StreamsCard deploymentId="d-1" workspaceId="ws-1" canWrite />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  listMock.mockReset();
  createMock.mockReset();
  startMock.mockReset();
  stopMock.mockReset();
  removeMock.mockReset();
});

describe('StreamsCard', () => {
  it('lists consumers with their counters, state and limits', async () => {
    listMock.mockResolvedValue(list([consumer()]));
    mount();
    expect(await screen.findByText('orders scorer')).toBeInTheDocument();
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.getByText(/4,200 messages, 4,300 rows, 3 errors/)).toBeInTheDocument();
    expect(screen.getByText(/1 of 2 consumers/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See evaluation limits' })).toHaveAttribute(
      'href',
      '/workspaces/ws-1/settings/usage',
    );
  });

  it('creates a Redis consumer with the documented body and does not echo the password', async () => {
    listMock.mockResolvedValue(list([]));
    createMock.mockResolvedValue(consumer());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Add consumer' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('Name'), 'orders scorer');
    await user.click(within(dialog).getByRole('radio', { name: 'Redis Streams' }));
    await user.type(within(dialog).getByLabelText('Read from'), 'orders:in');
    await user.type(within(dialog).getByLabelText('Write predictions to (optional)'), 'orders:out');
    await user.type(within(dialog).getByLabelText('Redis address'), 'rediss://redis.example.com:6380/0');
    const password = within(dialog).getByLabelText('Password (optional)');
    expect(password).toHaveAttribute('type', 'password');
    await user.type(password, 's3cret-value');
    await user.type(within(dialog).getByLabelText('Most messages per batch'), '100');
    await user.click(within(dialog).getByRole('button', { name: 'Add consumer' }));
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith('d-1', {
        name: 'orders scorer',
        kind: 'redis_streams',
        input: 'orders:in',
        output: 'orders:out',
        start: 'latest',
        max_batch: 100,
        url: 'rediss://redis.example.com:6380/0',
        password: 's3cret-value',
      }),
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.queryByText('s3cret-value')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('s3cret-value')).not.toBeInTheDocument();
  });

  it('sends no connection fields for the built-in queue', async () => {
    listMock.mockResolvedValue(list([]));
    createMock.mockResolvedValue(consumer({ kind: 'platform' }));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Add consumer' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('Name'), 'inbox');
    await user.type(within(dialog).getByLabelText('Read from'), 'in');
    expect(within(dialog).queryByLabelText('Password (optional)')).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Add consumer' }));
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith('d-1', { name: 'inbox', kind: 'platform', input: 'in', start: 'latest' }),
    );
  });

  it('stops a running consumer and starts a stopped one', async () => {
    listMock.mockResolvedValue(
      list([consumer(), consumer({ id: 'sc-2', name: 'idle', enabled: false, state: 'stopped' })]),
    );
    stopMock.mockResolvedValue(consumer({ enabled: false }));
    startMock.mockResolvedValue(consumer());
    const user = userEvent.setup();
    mount();
    await screen.findByText('idle');
    await user.click(screen.getByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(stopMock).toHaveBeenCalledWith('sc-1'));
    await user.click(screen.getByRole('button', { name: 'Start' }));
    await waitFor(() => expect(startMock).toHaveBeenCalledWith('sc-2'));
  });

  it('deletes after confirming', async () => {
    listMock.mockResolvedValue(list([consumer()]));
    removeMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('sc-1'));
  });

  it('disables adding at the evaluation limit', async () => {
    listMock.mockResolvedValue(list([consumer(), consumer({ id: 'sc-2' })], 2));
    mount();
    expect(await screen.findByRole('button', { name: 'Add consumer' })).toBeDisabled();
  });
});
