import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError } from 'axios';
import { AddDataDialog } from './AddDataDialog';
import { formatForFile, MAX_UPLOAD_BYTES } from './addData.helpers';

const m = vi.hoisted(() => ({
  uploadCsv: vi.fn(),
  uploadExcel: vi.fn(),
  uploadParquet: vi.fn(),
  uploadJson: vi.fn(),
  inspectExcel: vi.fn(),
  dsList: vi.fn(),
  kinds: vi.fn(),
  list: vi.fn(),
  create: vi.fn(),
  test: vi.fn(),
  tables: vi.fn(),
  preview: vi.fn(),
  register: vi.fn(),
  secretsList: vi.fn(),
  secretsCreate: vi.fn(),
  secretsDelete: vi.fn(),
  connDelete: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: {
    uploadCsv: m.uploadCsv,
    uploadExcel: m.uploadExcel,
    uploadParquet: m.uploadParquet,
    uploadJson: m.uploadJson,
    inspectExcel: m.inspectExcel,
    list: m.dsList,
  },
  connectionsApi: {
    kinds: m.kinds,
    list: m.list,
    create: m.create,
    test: m.test,
    tables: m.tables,
    preview: m.preview,
    registerAsDataSource: m.register,
    delete: m.connDelete,
  },
  secretsApi: { list: m.secretsList, create: m.secretsCreate, delete: m.secretsDelete },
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
  m.dsList.mockResolvedValue([]);
  m.kinds.mockResolvedValue({
    kinds: ['csv_upload', 'postgres', 'snowflake'],
    catalogue: [
      { kind: 'csv_upload', maturity: 'stable' },
      { kind: 'postgres', maturity: 'stable' },
      { kind: 'snowflake', maturity: 'experimental' },
    ],
  });
  m.inspectExcel.mockResolvedValue({
    sheets: [{ name: 'Sheet1', rows: 3, columns: 2 }],
    default_sheet: 'Sheet1',
  });
  m.list.mockResolvedValue([]);
  m.secretsList.mockResolvedValue([]);
  m.secretsDelete.mockResolvedValue(undefined);
  m.connDelete.mockResolvedValue(undefined);
});

describe('formatForFile', () => {
  it('maps extensions to an upload format', () => {
    expect(formatForFile('a.CSV')).toBe('csv');
    expect(formatForFile('a.xlsx')).toBe('excel');
    expect(formatForFile('a.xls')).toBe('excel');
    expect(formatForFile('a.parquet')).toBe('parquet');
    expect(formatForFile('a.json')).toBe('json');
    expect(formatForFile('a.JSONL')).toBe('json');
    expect(formatForFile('a.txt')).toBeNull();
  });
});

describe('Upload a file', () => {
  it.each([
    ['data.csv', 'uploadCsv'],
    ['book.xlsx', 'uploadExcel'],
    ['old.xls', 'uploadExcel'],
    ['cols.parquet', 'uploadParquet'],
    ['recs.jsonl', 'uploadJson'],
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

  it('lets the user pick a sheet of a multi-sheet workbook', async () => {
    m.inspectExcel.mockResolvedValue({
      sheets: [
        { name: 'Empty', rows: 0, columns: 0 },
        { name: 'Sales', rows: 120, columns: 6 },
        { name: 'Costs', rows: 40, columns: 3 },
      ],
      default_sheet: 'Sales',
    });
    m.uploadExcel.mockResolvedValue({ id: 'ds-1' });
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'b.xlsx'));
    const picker = await screen.findByLabelText('Sheet');
    // The first non-empty sheet is preselected.
    expect(picker).toHaveTextContent('Sales (120 rows, 6 columns)');
    await user.selectOptions(picker, 'Costs');
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    await waitFor(() => expect(m.uploadExcel).toHaveBeenCalledTimes(1));
    expect(m.uploadExcel.mock.calls[0][5]).toBe('Costs');
  });

  it('uploads the default sheet when the user does not change it', async () => {
    m.uploadExcel.mockResolvedValue({ id: 'ds-1' });
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'b.xlsx'));
    await screen.findByLabelText('Sheet');
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    await waitFor(() => expect(m.uploadExcel).toHaveBeenCalledTimes(1));
    expect(m.uploadExcel.mock.calls[0][5]).toBe('Sheet1');
  });

  it('shows a coded workbook error and blocks the upload', async () => {
    m.inspectExcel.mockRejectedValue(
      new AxiosError('request failed', 'ERR_BAD_REQUEST', undefined, undefined, {
        status: 422,
        statusText: '',
        headers: {},
        config: {} as never,
        data: { detail: 'password', code: 'excel_password_protected', params: {} },
      }),
    );
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'b.xlsx'));
    expect(await screen.findByText(/password-protected/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled();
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

  it('explains when the Excel extra is not installed (real server message)', async () => {
    m.uploadExcel.mockRejectedValue(
      axiosError(
        400,
        "could not parse Excel file: Missing optional dependency 'openpyxl'.  Use pip or conda to install openpyxl.",
      ),
    );
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'b.xlsx'));
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    expect(
      await screen.findByText(/Excel support isn't installed on this server/),
    ).toBeInTheDocument();
  });

  it('does not blame the server for a corrupt Excel file', async () => {
    m.uploadExcel.mockRejectedValue(
      axiosError(400, 'could not parse Excel file: File is not a zip file'),
    );
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'b.xlsx'));
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    expect(await screen.findByText(/File is not a zip file/)).toBeInTheDocument();
    expect(screen.queryByText(/isn't installed/)).not.toBeInTheDocument();
  });

  it('explains a missing Parquet engine', async () => {
    m.uploadParquet.mockRejectedValueOnce(
      axiosError(
        400,
        "could not parse Parquet file: Unable to find a usable engine; tried using: 'pyarrow', 'fastparquet'.",
      ),
    );
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'c.parquet'));
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    expect(await screen.findByText(/Parquet support isn't installed/)).toBeInTheDocument();
  });

  it('rejects a file over the server size limit before uploading', async () => {
    renderDialog();
    const big = new File(['x'], 'huge.csv');
    Object.defineProperty(big, 'size', { value: MAX_UPLOAD_BYTES + 1 });
    await userEvent.setup().upload(screen.getByLabelText('Data file'), big);
    expect(screen.getByText(/accepts files up to 64 MB/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled();
    expect(m.uploadCsv).not.toHaveBeenCalled();
  });

  it('shows the server size-limit message', async () => {
    m.uploadCsv.mockRejectedValue(axiosError(413, 'upload exceeds 64 MB cap'));
    renderDialog();
    const user = userEvent.setup();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'big.csv'));
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    expect(await screen.findByText(/upload exceeds 64 MB cap/)).toBeInTheDocument();
  });
});

describe('Connect a database', () => {
  function openDatabaseTab() {
    renderDialog();
    fireEvent.click(screen.getByRole('radio', { name: 'Connect a database' }));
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

    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(screen.getByLabelText('Connection name'), { target: { value: 'warehouse' } });
    fireEvent.change(screen.getByLabelText('Host'), { target: { value: 'db.local' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'hunter2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));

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

    fireEvent.change(await screen.findByLabelText('Table'), { target: { value: 'public.orders' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview rows' }));
    expect(await screen.findByText('7')).toBeInTheDocument();
    expect(m.preview).toHaveBeenCalledWith('ws-1', 'conn-1', { table: 'public.orders', limit: 50 });

    fireEvent.click(screen.getByRole('button', { name: 'Add data source' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('ws-1', {
        connection_id: 'conn-1',
        table: 'public.orders',
        name: undefined,
        snapshot: true,
      }),
    );
  });

  it('says only public addresses are reachable, and disables a connector that is not installed', async () => {
    m.kinds.mockResolvedValue({
      kinds: ['postgres', 'mysql'],
      catalogue: [
        { kind: 'postgres', maturity: 'stable', available: true },
        { kind: 'mysql', maturity: 'stable', available: false, missing_package: 'pymysql' },
      ],
    });
    openDatabaseTab();
    expect(await screen.findByText(/only to public addresses/i)).toBeInTheDocument();
    const mysql = await screen.findByRole('button', { name: /MySQL/ });
    expect(mysql).toBeDisabled();
    expect(mysql).toHaveTextContent('Not installed on this server');
    expect(screen.getByRole('button', { name: /PostgreSQL/ })).toBeEnabled();
  });

  it('offers the SSL setting and sends it with the connection', async () => {
    m.create.mockResolvedValue({ id: 'conn-1' });
    m.test.mockResolvedValue({ ok: true, error: null });
    m.tables.mockResolvedValue({ connection_id: 'conn-1', kind: 'postgres', tables: [] });
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(screen.getByLabelText('Connection name'), { target: { value: 'w' } });
    fireEvent.change(screen.getByLabelText('Host'), { target: { value: 'db.local' } });
    fireEvent.change(screen.getByLabelText('Secure connection (SSL)'), {
      target: { value: 'verify' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() =>
      expect(m.create).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({ config: { host: 'db.local', ssl_mode: 'verify' } }),
      ),
    );
  });

  it('shows the SSL failure in plain words', async () => {
    m.list.mockResolvedValue([{ id: 'conn-2', name: 'old', kind: 'postgres' }]);
    m.test.mockResolvedValue({ ok: false, error: 'x', error_code: 'ssl_failed' });
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(await screen.findByLabelText('Connection'), { target: { value: 'conn-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/secure \(SSL\/TLS\) connection failed/i);
  });

  it('shows a failed connection test and blocks registration', async () => {
    m.list.mockResolvedValue([{ id: 'conn-2', name: 'old', kind: 'postgres' }]);
    m.test.mockResolvedValue({ ok: false, error: 'password authentication failed' });
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(await screen.findByLabelText('Connection'), { target: { value: 'conn-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('password authentication failed');
    expect(screen.getByRole('button', { name: 'Add data source' })).toBeDisabled();
    expect(m.create).not.toHaveBeenCalled();
  });

  it('registers a SQL query for an existing connection', async () => {
    m.list.mockResolvedValue([{ id: 'conn-2', name: 'old', kind: 'postgres' }]);
    m.test.mockResolvedValue({ ok: true, error: null });
    m.tables.mockResolvedValue({ connection_id: 'conn-2', kind: 'postgres', tables: [] });
    m.register.mockResolvedValue({ id: 'ds-1' });
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(await screen.findByLabelText('Connection'), { target: { value: 'conn-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    fireEvent.click(await screen.findByRole('radio', { name: 'SQL query' }));
    fireEvent.change(screen.getByLabelText('SQL query'), { target: { value: 'SELECT 1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add data source' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('ws-1', {
        connection_id: 'conn-2',
        query: 'SELECT 1',
        name: undefined,
        snapshot: true,
      }),
    );
  });

  it('removes the secret and connection when the test fails, and does not stack on retry', async () => {
    m.secretsCreate.mockResolvedValue({ id: 'sec-1' });
    m.create.mockResolvedValue({ id: 'conn-1' });
    m.test.mockResolvedValue({ ok: false, error: 'Authentication failed.' });
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(screen.getByLabelText('Connection name'), { target: { value: 'w' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'pw' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Authentication failed.');
    await waitFor(() => expect(m.connDelete).toHaveBeenCalledWith('ws-1', 'conn-1'));
    expect(m.secretsDelete).toHaveBeenCalledWith('ws-1', 'sec-1');

    // Retry: the failed attempt was cleaned up, so a new one starts from scratch.
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => expect(m.connDelete).toHaveBeenCalledTimes(2));
    expect(m.secretsDelete).toHaveBeenCalledTimes(2);
  });

  it('cleans up the secret when creating the connection fails', async () => {
    m.secretsCreate.mockResolvedValue({ id: 'sec-9' });
    m.create.mockRejectedValue(axiosError(400, 'bad config'));
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(screen.getByLabelText('Connection name'), { target: { value: 'w' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'pw' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('bad config');
    expect(m.secretsDelete).toHaveBeenCalledWith('ws-1', 'sec-9');
    expect(m.connDelete).not.toHaveBeenCalled();
  });

  it('offers an optional service-account key for BigQuery', async () => {
    m.kinds.mockResolvedValue({
      kinds: ['bigquery'],
      catalogue: [{ kind: 'bigquery', maturity: 'experimental' }],
    });
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /bigquery/i }));
    expect(screen.getByLabelText(/Service-account key/)).toBeInTheDocument();
    expect(screen.getByText(/server's own Google credentials/)).toBeInTheDocument();
  });

  it('keeps duplicate preview column names as separate columns', async () => {
    m.list.mockResolvedValue([{ id: 'conn-2', name: 'old', kind: 'postgres' }]);
    m.test.mockResolvedValue({ ok: true, error: null });
    m.tables.mockResolvedValue({ connection_id: 'conn-2', kind: 'postgres', tables: ['t'] });
    m.preview.mockResolvedValue({
      columns: [
        { name: 'id', dtype: 'int64' },
        { name: 'id', dtype: 'int64' },
      ],
      row_count: 1,
      sample_rows: [{ id: 5 }],
    });
    openDatabaseTab();
    fireEvent.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    fireEvent.change(await screen.findByLabelText('Connection'), { target: { value: 'conn-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    fireEvent.change(await screen.findByLabelText('Table'), { target: { value: 't' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview rows' }));
    expect(await screen.findAllByRole('columnheader')).toHaveLength(2);
  });
});

describe('AddDataDialog careless-user states', () => {
  it('refuses a name that is already taken, with the reason beside the field', async () => {
    m.dsList.mockResolvedValue([{ id: 'x', name: 'sales.csv' }]);
    renderDialog();
    const input = screen.getByLabelText(/data file|archivo de datos/i);
    await userEvent.upload(input, new File(['a,b\n1,2\n'], 'sales.csv', { type: 'text/csv' }));
    expect(await screen.findByText(/already exists|ya existe/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^upload$|^subir$/i })).toBeDisabled();
    // typing another name clears it and allows the upload
    const name = screen.getByDisplayValue('sales.csv');
    await userEvent.clear(name);
    await userEvent.type(name, 'sales-2024');
    await waitFor(() => expect(screen.queryByText(/already exists|ya existe/i)).toBeNull());
    expect(screen.getByRole('button', { name: /^upload$|^subir$/i })).toBeEnabled();
  });

  it('refuses a name longer than the server accepts', async () => {
    renderDialog();
    await userEvent.upload(
      screen.getByLabelText(/data file|archivo de datos/i),
      new File(['a,b\n1,2\n'], `${'n'.repeat(130)}.csv`, { type: 'text/csv' }),
    );
    expect(await screen.findByText(/too long|demasiado largo/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^upload$|^subir$/i })).toBeDisabled();
  });
});
