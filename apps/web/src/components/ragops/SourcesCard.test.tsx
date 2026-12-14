import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SourcesCard } from './SourcesCard';

const create = vi.fn();
const sync = vi.fn();
const sources = vi.fn();

vi.mock('@/api/ragops', () => ({
  ragopsApi: {
    sources: () => sources(),
    source: () => Promise.resolve({ id: 's1', runs: [{ id: 'r1', trigger: 'manual', status: 'ok', seen: 3, added: 2, updated: 1, unchanged: 0, removed: 0, failed: 0, errors: [{ id: 'https://x/y', code: 'ragops_source_robots_blocked' }], error_code: null, note: null, started_at: '2026-12-14T10:00:00Z', finished_at: null }] }),
    sourceKinds: () =>
      Promise.resolve({
        kinds: ['s3', 'web', 'rest'],
        rest_presets: { notion: { label: 'Notion', config: { url: 'https://api.notion.com/v1/search' }, secret: '' } },
        connections: [{ id: 'c1', name: 'docs-bucket', kind: 's3' }],
        secrets: [{ id: 'sec1', name: 'api-token', kind: 'opaque' }],
        limits: { items_per_sync: 100, max_item_mb: 10, max_depth: 3, min_schedule_minutes: 15, sync_seconds: 900 },
        file_extensions: [],
      }),
    createSource: (...a: unknown[]) => create(...a),
    syncSource: (...a: unknown[]) => sync(...a),
    previewSource: vi.fn(),
    patchSource: vi.fn(),
    deleteSource: vi.fn(),
  },
}));

const pipeline = { id: 'p1', name: 'kb' } as never;
const row = { id: 's1', pipeline_id: 'p1', name: 'handbook', kind: 'web', config: {}, connection_id: null, secret_id: null, enabled: true, schedule_minutes: 60, status: 'ok', last_error: null, last_sync_at: '2026-12-14T10:00:00Z', next_sync_at: null, created_at: '2026-12-14T09:00:00Z' };

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe('<SourcesCard>', () => {
  beforeEach(() => {
    create.mockReset().mockResolvedValue(row);
    sync.mockReset().mockResolvedValue({ status: 'queued' });
    sources.mockReset().mockResolvedValue([row]);
  });

  it('lists sources with their status and starts a sync', async () => {
    render(wrap(<SourcesCard wsId="w1" pipeline={pipeline} canWrite />));
    expect(await screen.findByText('handbook')).toBeTruthy();
    expect(screen.getByText('Up to date')).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Sync now' }));
    await waitFor(() => expect(sync).toHaveBeenCalled());
  });

  it('shows the last syncs with the reason a page was skipped', async () => {
    render(wrap(<SourcesCard wsId="w1" pipeline={pipeline} canWrite />));
    await userEvent.click(await screen.findByRole('button', { name: 'handbook' }));
    expect(await screen.findByText(/2 new, 1 changed/)).toBeTruthy();
  });

  it('creates a web source from the dialog', async () => {
    sources.mockResolvedValue([]);
    render(wrap(<SourcesCard wsId="w1" pipeline={pipeline} canWrite />));
    await userEvent.click(await screen.findByRole('button', { name: 'Add a source' }));
    await userEvent.type(await screen.findByLabelText('Name'), 'docs');
    await userEvent.type(screen.getByLabelText('Starting pages (one per line)'), 'https://docs.example.com/');
    await userEvent.click(screen.getByRole('button', { name: 'Add source' }));
    await waitFor(() => expect(create).toHaveBeenCalled());
    expect(create.mock.calls[0][1]).toMatchObject({ name: 'docs', kind: 'web', config: { urls: ['https://docs.example.com/'] } });
  });

  it('hides the buttons from read-only members', async () => {
    render(wrap(<SourcesCard wsId="w1" pipeline={pipeline} canWrite={false} />));
    await screen.findByText('handbook');
    expect(screen.queryByRole('button', { name: 'Sync now' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add a source' })).toBeNull();
  });
});
