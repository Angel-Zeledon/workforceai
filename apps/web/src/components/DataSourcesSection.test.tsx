import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { DataSourcesSection } from './DataSourcesSection';

const m = vi.hoisted(() => ({ list: vi.fn(), remove: vi.fn(), usage: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: m.list, remove: m.remove, usage: m.usage },
  connectionsApi: { kinds: vi.fn().mockResolvedValue({ kinds: [], catalogue: [] }) },
}));
vi.mock('./AnalyzeDatasetModal', () => ({ AnalyzeDatasetModal: () => null }));
vi.mock('./DatasetExploreModal', () => ({ DatasetExploreModal: () => null }));
vi.mock('./SampleDatasetsBrowserModal', () => ({ SampleDatasetsBrowserModal: () => null }));

function renderSection() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <DataSourcesSection workspaceId="ws-1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.list.mockResolvedValue([
    {
      id: 'ds-1',
      workspace_id: 'ws-1',
      name: 'sales.parquet',
      kind: 'parquet_upload',
      description: null,
      config: { rows: 10, size_bytes: 2048, columns: ['a'] },
      created_at: '',
      created_by: 'u',
    },
  ]);
  m.remove.mockResolvedValue(undefined);
  m.usage.mockResolvedValue({ experiments: 0, analyses: 0, schedules: 0 });
});

describe('DataSourcesSection', () => {
  it('lists non-CSV sources and opens the Add data dialog', async () => {
    renderSection();
    expect(await screen.findByText('sales.parquet')).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole('button', { name: 'Add data' }));
    expect(await screen.findByRole('radio', { name: 'Upload a file' })).toBeInTheDocument();
  });

  it('confirms deletion in an in-app dialog, not window.confirm', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    renderSection();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Delete sales.parquet' }));
    expect(await screen.findByText(/Delete "sales.parquet"\?/)).toBeInTheDocument();
    expect(m.remove).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.remove).toHaveBeenCalledWith('ds-1'));
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it('cancelling the delete dialog keeps the data source', async () => {
    renderSection();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Delete sales.parquet' }));
    await user.click(await screen.findByRole('button', { name: 'Cancel' }));
    expect(m.remove).not.toHaveBeenCalled();
  });

  it('warns about the experiments, analyses and schedules that use the source', async () => {
    m.usage.mockResolvedValue({ experiments: 2, analyses: 1, schedules: 1 });
    renderSection();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Delete sales.parquet' }));
    expect(await screen.findByText('This data source is still in use')).toBeInTheDocument();
    expect(screen.getByText('2 experiments use it')).toBeInTheDocument();
    expect(screen.getByText('1 analysis uses it')).toBeInTheDocument();
    expect(screen.getByText('1 retraining schedule depends on it')).toBeInTheDocument();
    expect(m.usage).toHaveBeenCalledWith('ds-1');
  });

  it('shows no warning for an unused source', async () => {
    renderSection();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Delete sales.parquet' }));
    await waitFor(() => expect(m.usage).toHaveBeenCalled());
    expect(screen.queryByText('This data source is still in use')).not.toBeInTheDocument();
  });

  it('clears a failed delete when the dialog is reopened', async () => {
    m.remove.mockRejectedValueOnce(new Error('boom'));
    renderSection();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Delete sales.parquet' }));
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    expect(await screen.findByText('boom')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    await user.click(screen.getByRole('button', { name: 'Delete sales.parquet' }));
    await screen.findByRole('dialog');
    expect(screen.queryByText('boom')).not.toBeInTheDocument();
  });
});
