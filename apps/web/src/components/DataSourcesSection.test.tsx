import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { DataSourcesSection } from './DataSourcesSection';

const m = vi.hoisted(() => ({ list: vi.fn(), remove: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: m.list, remove: m.remove },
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
});
