import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Queries } from './Queries';

const m = vi.hoisted(() => ({
  run: vi.fn(),
  create: vi.fn(),
  schema: vi.fn(),
  list: vi.fn(),
  canWrite: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  connectionsApi: { list: vi.fn().mockResolvedValue([]) },
  dataSourcesApi: {
    list: vi.fn().mockResolvedValue([{ id: 'ds1', name: 'sales', kind: 'csv_upload' }]),
  },
  queriesApi: {
    run: m.run,
    compile: vi.fn(),
    schema: m.schema,
    columns: vi.fn().mockResolvedValue([]),
    saved: {
      list: m.list,
      get: vi.fn(),
      create: m.create,
      update: vi.fn(),
      remove: vi.fn(),
      versions: vi.fn().mockResolvedValue({ items: [], current: 1 }),
      run: vi.fn(),
    },
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: m.canWrite.value }),
}));

const RESULT = {
  columns: [
    { name: 'region', type: 'text' },
    { name: 'units', type: 'integer' },
  ],
  rows: [
    ['north', 4],
    ['south', 2],
  ],
  row_count: 2,
  truncated: false,
  row_limit: 1000,
  elapsed_ms: 5,
  source: { kind: 'upload', dialect: 'sqlite', table: 'data' },
  source_truncated: false,
  mode: 'sql',
  sql: 'SELECT 1',
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/queries']}>
        <Routes>
          <Route path="/workspaces/:wsId/queries" element={<Queries />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.schema.mockResolvedValue({ dialect: 'sqlite', tables: [{ name: 'data', columns: [{ name: 'region', type: 'text' }] }], truncated: false });
  m.list.mockResolvedValue({ items: [], total: 0 });
  m.run.mockResolvedValue(RESULT);
  m.create.mockResolvedValue({ id: 'q1', name: 'By region', version: 1, mode: 'sql', parameters: [] });
});

describe('Queries page', () => {
  it('lists the tables of the chosen file and runs a query with typed parameters', async () => {
    renderPage();
    expect(await screen.findByText('data')).toBeInTheDocument();
    const box = screen.getByLabelText(/SQL query/i);
    await userEvent.click(box);
    await userEvent.paste('SELECT region FROM data WHERE units > :min');
    // the placeholder became a parameter row
    const value = await screen.findByLabelText('Value of min');
    await userEvent.type(value, '3');
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(m.run).toHaveBeenCalled());
    const body = m.run.mock.calls[0]![1];
    expect(body.sql).toBe('SELECT region FROM data WHERE units > :min');
    expect(body.data_source_id).toBe('ds1');
    expect(body.parameters).toEqual([{ name: 'min', type: 'text' }]);
    expect(body.params).toEqual({ min: '3' });
    expect(await screen.findByText('north')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Download CSV/ })).toBeInTheDocument();
  });

  it('shows a coded error from the server', async () => {
    m.run.mockRejectedValue(new Error('boom'));
    renderPage();
    await screen.findByText('data');
    await userEvent.click(screen.getByLabelText(/SQL query/i));
    await userEvent.paste('SELECT 1');
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  it('saves a query with its parameters', async () => {
    renderPage();
    await screen.findByText('data');
    await userEvent.click(screen.getByLabelText(/SQL query/i));
    await userEvent.paste('SELECT 1');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await userEvent.type(await screen.findByLabelText('Name'), 'By region');
    await userEvent.click(screen.getAllByRole('button', { name: 'Save' }).at(-1)!);
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0]![1]).toMatchObject({ name: 'By region', sql: 'SELECT 1', data_source_id: 'ds1' });
  });

  it('hides saving for read-only roles', async () => {
    m.canWrite.value = false;
    renderPage();
    await screen.findByText('data');
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
  });
});
