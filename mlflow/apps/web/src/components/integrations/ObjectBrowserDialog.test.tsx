import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ObjectBrowserDialog } from './ObjectBrowserDialog';
import { crumbs, formatBytes, isBrowsableKind } from './integrations.helpers';

const m = vi.hoisted(() => ({
  browse: vi.fn(),
  preview: vi.fn(),
  register: vi.fn(),
  dsList: vi.fn(),
}));

vi.mock('@/api/integrations', () => ({ integrationsApi: { browse: m.browse } }));
vi.mock('@/api/endpoints', () => ({
  connectionsApi: { preview: m.preview, registerAsDataSource: m.register },
  dataSourcesApi: { list: m.dsList },
}));

function level(over: Record<string, unknown> = {}) {
  return {
    connection_id: 'c1',
    kind: 's3',
    path: '',
    parent: null,
    prefixes: [{ name: 'sales', path: 'sales/' }],
    objects: [
      { name: 'readme.txt', path: 'readme.txt', size: 12, modified: null, format: null },
      { name: 'top.csv', path: 'top.csv', size: 2048, modified: null, format: 'csv' },
    ],
    next_cursor: null,
    delta: false,
    ...over,
  };
}

function renderDialog(kind = 's3', onCreated = vi.fn(), onClose = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ObjectBrowserDialog
        workspaceId="ws-1"
        connectionId="c1"
        kind={kind}
        open
        onClose={onClose}
        onCreated={onCreated}
      />
    </QueryClientProvider>,
  );
  return { onCreated, onClose };
}

beforeEach(() => {
  vi.clearAllMocks();
  m.dsList.mockResolvedValue([]);
  m.browse.mockResolvedValue(level());
  m.preview.mockResolvedValue({
    columns: [{ name: 'a', dtype: 'int64' }],
    row_count: null,
    sample_rows: [{ a: 1 }, { a: 2 }],
  });
  m.register.mockResolvedValue({ id: 'ds1', name: 'top' });
});

describe('helpers', () => {
  it('formats sizes and breadcrumbs', () => {
    expect(formatBytes(null)).toBe('');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2 KB');
    expect(crumbs('a/b/', '/')).toEqual([
      { name: 'a', path: 'a/' },
      { name: 'b', path: 'a/b/' },
    ]);
    expect(crumbs('main.sales', '.').map((c) => c.path)).toEqual(['main', 'main.sales']);
    expect(isBrowsableKind('gcs')).toBe(true);
    expect(isBrowsableKind('postgres')).toBe(false);
  });
});

describe('ObjectBrowserDialog (bucket)', () => {
  it('lists folders and files and disables unreadable file types', async () => {
    renderDialog();
    expect(await screen.findByText('top.csv')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Pick readme.txt' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Pick top.csv' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Add data source' })).toBeDisabled();
  });

  it('opens a folder with the folder path and picks a file to preview and add', async () => {
    const user = userEvent.setup();
    const { onCreated, onClose } = renderDialog();
    await user.click(await screen.findByRole('button', { name: 'Open sales' }));
    await waitFor(() => expect(m.browse).toHaveBeenLastCalledWith('ws-1', 'c1', { path: 'sales/', cursor: null }));

    await user.click(await screen.findByRole('button', { name: 'Pick top.csv' }));
    await user.click(screen.getByRole('button', { name: 'Preview rows' }));
    await waitFor(() =>
      expect(m.preview).toHaveBeenCalledWith('ws-1', 'c1', { table: 'top.csv', limit: 50 }),
    );
    await user.click(screen.getByRole('button', { name: 'Add data source' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('ws-1', {
        connection_id: 'c1',
        table: 'top.csv',
        name: 'top',
        snapshot: true,
      }),
    );
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith('top'));
    expect(onClose).toHaveBeenCalled();
  });

  it('uses a whole folder as one dataset', async () => {
    const user = userEvent.setup();
    renderDialog();
    await user.click(await screen.findByRole('button', { name: 'Use folder sales as one dataset' }));
    expect(screen.getByText(/read as one dataset/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add data source' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('ws-1', expect.objectContaining({ table: 'sales/' })),
    );
  });

  it('pages with the cursor', async () => {
    m.browse
      .mockResolvedValueOnce(level({ next_cursor: 'c2' }))
      .mockResolvedValueOnce(level({ prefixes: [], objects: [{ name: 'late.csv', path: 'late.csv', size: 1, modified: null, format: 'csv' }] }));
    const user = userEvent.setup();
    renderDialog();
    await user.click(await screen.findByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('late.csv')).toBeInTheDocument();
    expect(m.browse).toHaveBeenLastCalledWith('ws-1', 'c1', { path: '', cursor: 'c2' });
  });

  it('offers a Delta folder as a table', async () => {
    m.browse.mockResolvedValue(level({ delta: true, path: 'tbl/' }));
    renderDialog();
    expect(await screen.findByRole('button', { name: 'Use this Delta table' })).toBeInTheDocument();
  });

  it('blocks a name that is already taken', async () => {
    m.dsList.mockResolvedValue([{ name: 'top' }]);
    const user = userEvent.setup();
    renderDialog();
    await user.click(await screen.findByRole('button', { name: 'Pick top.csv' }));
    expect(await screen.findByText(/already/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add data source' })).toBeDisabled();
  });

  it('shows a coded failure of the listing', async () => {
    m.browse.mockRejectedValue(new Error('bucket not found'));
    renderDialog();
    expect(await screen.findByRole('alert')).toHaveTextContent(/bucket not found/i);
  });
});

describe('ObjectBrowserDialog (Databricks catalog)', () => {
  it('walks catalog, schema and table and registers the three-part name', async () => {
    m.browse.mockImplementation((_w: string, _c: string, p: { path?: string }) => {
      if (!p.path)
        return Promise.resolve(level({ kind: 'databricks', prefixes: [{ name: 'main', path: 'main' }], objects: [] }));
      if (p.path === 'main')
        return Promise.resolve(level({ path: 'main', prefixes: [{ name: 'sales', path: 'main.sales' }], objects: [] }));
      return Promise.resolve(
        level({
          path: 'main.sales',
          prefixes: [],
          objects: [{ name: 'orders', path: 'main.sales.orders', size: null, modified: null, format: 'table' }],
        }),
      );
    });
    const user = userEvent.setup();
    renderDialog('databricks');
    await user.click(await screen.findByRole('button', { name: 'Open main' }));
    await user.click(await screen.findByRole('button', { name: 'Open sales' }));
    await user.click(await screen.findByRole('button', { name: 'Pick orders' }));
    await user.click(screen.getByRole('button', { name: 'Add data source' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('ws-1', expect.objectContaining({ table: 'main.sales.orders' })),
    );
  });
});
