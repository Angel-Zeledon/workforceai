import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError } from 'axios';
import { AddDataDialog } from './AddDataDialog';
import { formatForFile } from './addData.helpers';

const m = vi.hoisted(() => ({
  uploadCsv: vi.fn(),
  uploadExcel: vi.fn(),
  uploadParquet: vi.fn(),
  kinds: vi.fn(),
  list: vi.fn(),
  create: vi.fn(),
  test: vi.fn(),
  tables: vi.fn(),
  preview: vi.fn(),
  register: vi.fn(),
  secretsList: vi.fn(),
  secretsCreate: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: {
    uploadCsv: m.uploadCsv,
    uploadExcel: m.uploadExcel,
    uploadParquet: m.uploadParquet,
  },
  connectionsApi: {
    kinds: m.kinds,
    list: m.list,
    create: m.create,
    test: m.test,
    tables: m.tables,
    preview: m.preview,
    registerAsDataSource: m.register,
  },
  secretsApi: { list: m.secretsList, create: m.secretsCreate },
}));

function axiosError(status: number, detail: string) {
  return new AxiosError('request failed', 'ERR_BAD_REQUEST', undefined, undefined, {
    status,
    statusText: '',
    headers: {},
    config: {} as never,
    data: { detail },
  });
}

function renderDialog(onClose = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <AddDataDialog workspaceId="ws-1" open onClose={onClose} />
    </QueryClientProvider>,
  );
  return onClose;
}

beforeEach(() => {
  vi.clearAllMocks();
  m.kinds.mockResolvedValue({
    kinds: ['csv_upload', 'postgres', 'snowflake'],
    catalogue: [
      { kind: 'csv_upload', maturity: 'stable' },
      { kind: 'postgres', maturity: 'stable' },
      { kind: 'snowflake', maturity: 'experimental' },
    ],
  });
  m.list.mockResolvedValue([]);
  m.secretsList.mockResolvedValue([]);
});

describe('formatForFile', () => {
  it('maps extensions to an upload format', () => {
    expect(formatForFile('a.CSV')).toBe('csv');
    expect(formatForFile('a.xlsx')).toBe('excel');
    expect(formatForFile('a.xls')).toBe('excel');
    expect(formatForFile('a.parquet')).toBe('parquet');
    expect(formatForFile('a.txt')).toBeNull();
  });
});

describe('Upload a file', () => {
  it.each([
    ['data.csv', 'uploadCsv'],
    ['book.xlsx', 'uploadExcel'],
    ['old.xls', 'uploadExcel'],
    ['cols.parquet', 'uploadParquet'],
  ] as const)('routes %s to %s', async (fileName, fn) => {
    m[fn].mockResolvedValue({ id: 'ds-1' });
    const onClose = renderDialog();
    const user = userEvent.setup();
    await user.upload(
      screen.getByLabelText('Data file'),
      new File(['x'], fileName, { type: 'application/octet-stream' }),
    );
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    await waitFor(() => expect(m[fn]).toHaveBeenCalledTimes(1));
    expect(m[fn].mock.calls[0][1]).toHaveProperty('name', fileName);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('states that Excel reads the first sheet', async () => {
    renderDialog();
    await userEvent
      .setup()
      .upload(screen.getByLabelText('Data file'), new File(['x'], 'b.xlsx'));
    expect(screen.getByText(/first sheet/i)).toBeInTheDocument();
  });

  it('rejects unsupported extensions', async () => {
    renderDialog();
    // applyAccept:false so the browser-level accept filter does not hide the file.
    await userEvent
      .setup({ applyAccept: false })
      .upload(screen.getByLabelText('Data file'), new File(['x'], 'notes.txt'));
    expect(screen.getByText(/not supported/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled();
  });

  it('explains when the Excel extra is not installed', async () => {
    m.uploadExcel.mockRejectedValue(
      axiosError(422, "Missing optional dependency 'openpyxl'"),
    );
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'b.xlsx'));
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    expect(
      await screen.findByText(/Excel support isn't installed on this server/),
    ).toBeInTheDocument();
  });

  it('shows the server size-limit message', async () => {
    m.uploadCsv.mockRejectedValue(axiosError(413, 'upload exceeds 64 MB cap'));
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'big.csv'));
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    expect(await screen.findByText('upload exceeds 64 MB cap')).toBeInTheDocument();
  });
});

describe('Connect a database', () => {
  async function openDatabaseTab() {
    const user = userEvent.setup();
    renderDialog();
    await user.click(screen.getByRole('radio', { name: 'Connect a database' }));
    return user;
  }

  it('lists connectors with an Experimental badge and hides file kinds', async () => {
    await openDatabaseTab();
    expect(await screen.findByRole('button', { name: /PostgreSQL/ })).toBeInTheDocument();
    const snow = screen.getByRole('button', { name: /snowflake/i });
    expect(snow).toHaveTextContent('Experimental');
    expect(screen.getByRole('button', { name: /PostgreSQL/ })).not.toHaveTextContent(
      'Experimental',
    );
    expect(screen.queryByText(/csv/i)).not.toBeInTheDocument();
  });

  it('creates a connection, tests it, previews a table and registers it', async () => {
    m.secretsCreate.mockResolvedValue({ id: 'sec-1' });
    m.create.mockResolvedValue({ id: 'conn-1' });
    m.test.mockResolvedValue({ ok: true, error: null });
    m.tables.mockResolvedValue({ connection_id: 'conn-1', kind: 'postgres', tables: ['public.orders'] });
    m.preview.mockResolvedValue({
      columns: [{ name: 'id', dtype: 'int64' }],
      row_count: 42,
      sample_rows: [{ id: 7 }],
    });
    m.register.mockResolvedValue({ id: 'ds-9' });

    const user = await openDatabaseTab();
    await user.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    await user.type(screen.getByLabelText('Connection name'), 'warehouse');
    await user.type(screen.getByLabelText('Host'), 'db.local');
    await user.type(screen.getByLabelText('Password'), 'hunter2');
    await user.click(screen.getByRole('button', { name: 'Test connection' }));

    expect(await screen.findByText('Connection works')).toBeInTheDocument();
    expect(m.secretsCreate).toHaveBeenCalledWith('ws-1', expect.objectContaining({ value: 'hunter2' }));
    expect(m.create).toHaveBeenCalledWith(
      'ws-1',
      expect.objectContaining({
        name: 'warehouse',
        kind: 'postgres',
        secret_id: 'sec-1',
        config: { host: 'db.local' },
      }),
    );
    expect(m.test).toHaveBeenCalledWith('ws-1', 'conn-1');

    await user.selectOptions(await screen.findByLabelText('Table'), 'public.orders');
    await user.click(screen.getByRole('button', { name: 'Preview rows' }));
    expect(await screen.findByText('7')).toBeInTheDocument();
    expect(m.preview).toHaveBeenCalledWith('ws-1', 'conn-1', { table: 'public.orders', limit: 10 });

    await user.click(screen.getByRole('button', { name: 'Add data source' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('ws-1', {
        connection_id: 'conn-1',
        table: 'public.orders',
        name: undefined,
      }),
    );
  }, 20000);

  it('shows a failed connection test and blocks registration', async () => {
    m.list.mockResolvedValue([{ id: 'conn-2', name: 'old', kind: 'postgres' }]);
    m.test.mockResolvedValue({ ok: false, error: 'password authentication failed' });
    const user = await openDatabaseTab();
    await user.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    await user.selectOptions(await screen.findByLabelText('Connection'), 'conn-2');
    await user.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('password authentication failed');
    expect(screen.getByRole('button', { name: 'Add data source' })).toBeDisabled();
    expect(m.create).not.toHaveBeenCalled();
  });

  it('registers a SQL query for an existing connection', async () => {
    m.list.mockResolvedValue([{ id: 'conn-2', name: 'old', kind: 'postgres' }]);
    m.test.mockResolvedValue({ ok: true, error: null });
    m.tables.mockResolvedValue({ connection_id: 'conn-2', kind: 'postgres', tables: [] });
    m.register.mockResolvedValue({ id: 'ds-1' });
    const user = await openDatabaseTab();
    await user.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    await user.selectOptions(await screen.findByLabelText('Connection'), 'conn-2');
    await user.click(screen.getByRole('button', { name: 'Test connection' }));
    await user.click(await screen.findByRole('radio', { name: 'SQL query' }));
    await user.type(screen.getByLabelText('SQL query'), 'SELECT 1');
    await user.click(screen.getByRole('button', { name: 'Add data source' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('ws-1', {
        connection_id: 'conn-2',
        query: 'SELECT 1',
        name: undefined,
      }),
    );
  });
});
