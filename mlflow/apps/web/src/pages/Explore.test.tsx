import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Explore } from './Explore';

const m = vi.hoisted(() => ({
  sources: vi.fn(),
  schema: vi.fn(),
  run: vi.fn(),
  list: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  remove: vi.fn(),
  canWrite: true,
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dataSourcesApi: { list: (...a: unknown[]) => m.sources(...a), get: vi.fn(async () => ({ id: 'ds1', name: 'sales' })) },
  // The shell's breadcrumb reads these; mocked so the tests never touch the network.
  workspacesApi: { get: vi.fn(async () => ({ id: 'w1', name: 'Studio' })) },
}));
vi.mock('@/api/pivot', async (orig) => ({
  ...(await orig<typeof import('@/api/pivot')>()),
  pivotApi: {
    schema: (...a: unknown[]) => m.schema(...a),
    run: (...a: unknown[]) => m.run(...a),
    list: (...a: unknown[]) => m.list(...a),
    create: (...a: unknown[]) => m.create(...a),
    update: (...a: unknown[]) => m.update(...a),
    get: vi.fn(async () => {
      throw new Error('not found');
    }),
    remove: (...a: unknown[]) => m.remove(...a),
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite, isAdmin: false }),
}));

const SCHEMA = {
  rows: 120,
  truncated: false,
  columns: [
    { name: 'region', kind: 'categorical', distinct: 4 },
    { name: 'units', kind: 'numeric', distinct: 7 },
    { name: 'date', kind: 'datetime', distinct: 120 },
  ],
  kinds: ['pivot', 'segment_compare', 'cohort', 'funnel'],
  functions: ['sum', 'mean', 'median', 'min', 'max', 'count', 'nunique'],
  buckets: ['day', 'week', 'month', 'quarter', 'year'],
  date_parts: ['year', 'quarter', 'month', 'day', 'weekday', 'hour'],
  operators: {
    numeric: ['eq', 'gt'],
    categorical: ['eq', 'in'],
    boolean: ['eq'],
    datetime: ['eq', 'between'],
  },
  percent_of: ['row', 'column', 'total'],
  chart_types: ['bar'],
  cohort_periods: ['week', 'month', 'quarter'],
  metrics: [{ slug: 'rev', name: 'Revenue', unit: null, currency: null, version: 2 }],
  limits: {
    max_cells: 20000,
    max_row_dims: 3,
    max_column_dims: 2,
    max_measures: 6,
    max_filters: 8,
    max_top_n: 50,
    max_steps: 10,
    max_periods: 24,
    max_rows_read: 200000,
    max_saved: 50,
    saved: 0,
  },
};

const RESULT = {
  spec: {},
  result: {
    kind: 'pivot',
    row_dims: [{ label: 'region', column: 'region', kind: 'category' }],
    header_levels: [[{ label: 'Total', span: 1, total: true }]],
    leaves: [{ id: 'total|0', measure: 'rows', total: true }],
    rows: [
      { type: 'data', keys: ['north'], specials: [null], cells: [30] },
      { type: 'data', keys: ['other-ish'], specials: ['other'], cells: [12] },
      { type: 'total', keys: [], cells: [42] },
    ],
    measures: [{ alias: 'rows', fn: 'count', percent: false, value: 'number' }],
    chart: { x: ['north', 'south'], x_kind: 'category', series: [{ name: 'rows', values: [30, 12] }], suggested: 'bar', truncated_series: false },
    meta: { input_rows: 120, matched_rows: 120, truncated_input: true, elapsed_ms: 3, cells: 3, metrics: [] },
  },
};

function renderPage(url = '/workspaces/w1/explore') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/explore" element={<Explore />} />
          <Route path="/workspaces/:wsId/datasets" element={<p>datasets page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Explore', () => {
  beforeEach(() => {
    Object.values(m).forEach((f) => typeof f === 'function' && 'mockReset' in f && f.mockReset());
    m.canWrite = true;
    m.sources.mockResolvedValue([{ id: 'ds1', name: 'sales' }]);
    m.schema.mockResolvedValue(SCHEMA);
    m.list.mockResolvedValue([]);
    m.run.mockResolvedValue(RESULT);
    m.create.mockResolvedValue({});
  });

  it('points to datasets when there are none', async () => {
    m.sources.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText('No datasets to explore')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Go to datasets/ })).toHaveAttribute('href', '/workspaces/w1/datasets');
  });

  it('keeps Run disabled until a field is chosen, then runs the spec and shows the grid', async () => {
    const user = userEvent.setup();
    renderPage();
    const run = await screen.findByRole('button', { name: 'Run' });
    expect(run).toBeDisabled();
    expect(screen.getByText('Choose at least one complete row or column field.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Add a row field' }));
    await user.selectOptions(screen.getByLabelText('Rows field 1'), 'region');
    expect(run).toBeEnabled();
    await user.click(run);

    await waitFor(() => expect(m.run).toHaveBeenCalled());
    expect(m.run.mock.calls[0]!.slice(0, 2)).toEqual(['w1', 'ds1']);
    expect(m.run.mock.calls[0]![2]).toMatchObject({ kind: 'pivot', rows: [{ column: 'region' }], measures: [{ fn: 'count' }] });

    const grid = await screen.findByTestId('pivot-grid');
    expect(within(grid).getByText('north')).toBeInTheDocument();
    expect(within(grid).getByText('Other')).toBeInTheDocument();
    expect(within(grid).getAllByText('Total').length).toBeGreaterThan(0);
    expect(screen.getByTestId('explore-meta')).toHaveTextContent(/120 of 120 rows matched/);
    expect(screen.getByTestId('explore-meta')).toHaveTextContent(/evaluation reads a limited number of rows/);
  });

  it('shows the coded error of a refused pivot', async () => {
    m.run.mockRejectedValue(new Error('boom'));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Add a row field' }));
    await user.selectOptions(screen.getByLabelText('Rows field 1'), 'region');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  it('saves with a name for writers and hides saving for viewers', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Add a row field' }));
    await user.selectOptions(screen.getByLabelText('Rows field 1'), 'region');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByTestId('pivot-grid');
    await user.type(screen.getByLabelText('Name to save'), 'By region');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0]![1]).toMatchObject({ name: 'By region', data_source_id: 'ds1' });
  });

  it('hides saving from viewers', async () => {
    m.canWrite = false;
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Add a row field' }));
    await user.selectOptions(screen.getByLabelText('Rows field 1'), 'region');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByTestId('pivot-grid');
    expect(screen.queryByLabelText('Name to save')).toBeNull();
    expect(screen.getByRole('button', { name: /Download CSV/ })).toBeInTheDocument();
  });

  it('opens a saved exploration and runs it', async () => {
    m.list.mockResolvedValue([
      { id: 'p1', name: 'Weekly', kind: 'pivot', data_source_id: 'ds1', spec: { kind: 'pivot', rows: [{ column: 'region' }], measures: [{ fn: 'count' }] } },
    ]);
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /^Weekly/ }));
    await waitFor(() => expect(m.run).toHaveBeenCalled());
    expect(m.run.mock.calls[0]![2]).toMatchObject({ rows: [{ column: 'region' }] });
    expect(await screen.findByLabelText('Rows field 1')).toHaveValue('region');
  });

  async function runRegion(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole('button', { name: 'Add a row field' }));
    await user.selectOptions(screen.getByLabelText('Rows field 1'), 'region');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await screen.findByTestId('pivot-grid');
  }

  it('switches to a chart, picks a type and stores it in the saved spec', async () => {
    m.create.mockResolvedValue({ id: 'p9', name: 'Chart', kind: 'pivot', data_source_id: 'ds1', spec: {} });
    const user = userEvent.setup();
    renderPage();
    await runRegion(user);
    await user.click(screen.getByRole('radio', { name: 'Chart' }));
    expect(await screen.findByTestId('pivot-chart')).toHaveAttribute('aria-label', expect.stringContaining('Bars chart'));
    await user.selectOptions(screen.getByLabelText('Chart type'), 'line');
    expect(screen.getByTestId('pivot-chart')).toHaveAttribute('aria-label', expect.stringContaining('Lines chart'));
    await user.type(screen.getByLabelText('Name to save'), 'Chart');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0]![1].spec).toMatchObject({ chart: { type: 'line' } });
  });

  const SAVED = {
    id: 'p1',
    name: 'Weekly',
    kind: 'pivot',
    data_source_id: 'ds1',
    owner: { id: 'u1', name: 'Ana' },
    updated_at: '2026-12-01T10:00:00Z',
    spec: { kind: 'pivot', rows: [{ column: 'region' }], measures: [{ fn: 'count' }], chart: { type: 'area' } },
  };

  it('shows the owner, opens a saved pivot on its chart and renames it inline', async () => {
    m.list.mockResolvedValue([SAVED]);
    m.update.mockResolvedValue({ ...SAVED, name: 'Weekly sales' });
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText(/Owner: Ana/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Rename Weekly' }));
    const box = screen.getByLabelText('New name for Weekly');
    await user.clear(box);
    await user.type(box, 'Weekly sales');
    await user.click(screen.getByRole('button', { name: 'Rename' }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith('w1', 'p1', { name: 'Weekly sales' }));
    await user.click(screen.getByRole('button', { name: /^Weekly/ }));
    expect(await screen.findByTestId('pivot-chart')).toHaveAttribute('aria-label', expect.stringContaining('Area chart'));
  });

  it('shows the coded error when a rename name is taken', async () => {
    m.list.mockResolvedValue([SAVED]);
    m.update.mockRejectedValue(Object.assign(new Error('x'), { response: { status: 409, data: { code: 'pivot_name_taken', params: {}, detail: 'x' } } }));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Rename Weekly' }));
    await user.click(screen.getByRole('button', { name: 'Rename' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/already exists on this data source/);
  });

  it('updates the saved spec, or saves a copy under a new name', async () => {
    m.list.mockResolvedValue([SAVED]);
    m.update.mockResolvedValue(SAVED);
    m.create.mockResolvedValue({ ...SAVED, id: 'p2', name: 'Copy' });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /^Weekly/ }));
    await screen.findByTestId('pivot-chart');
    await user.click(screen.getByRole('button', { name: 'Update saved' }));
    await waitFor(() => expect(m.update).toHaveBeenCalledWith('w1', 'p1', { spec: expect.objectContaining({ kind: 'pivot', chart: { type: 'area' } }) }));
    expect(await screen.findByText(/"Weekly" was updated/)).toBeInTheDocument();
    await user.type(screen.getByLabelText('Name to save'), 'Copy');
    await user.click(screen.getByRole('button', { name: 'Save as copy' }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0]![1]).toMatchObject({ name: 'Copy', data_source_id: 'ds1' });
  });

  it('shows the owner-only error when updating someone else\'s pivot', async () => {
    m.list.mockResolvedValue([SAVED]);
    m.update.mockRejectedValue(Object.assign(new Error('x'), { response: { status: 403, data: { code: 'pivot_owner_only', params: {}, detail: 'x' } } }));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /^Weekly/ }));
    await screen.findByTestId('pivot-chart');
    await user.click(screen.getByRole('button', { name: 'Update saved' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Only the owner of this pivot/);
  });

  it('opens on the dataset and equality filters of a dashboard drill link', async () => {
    m.sources.mockResolvedValue([
      { id: 'ds0', name: 'other' },
      { id: 'ds1', name: 'sales' },
    ]);
    const user = userEvent.setup();
    renderPage('/workspaces/w1/explore?dataset=ds1&filter=region:north&filter=date:2026-01-01T10:00');
    await screen.findByLabelText('Filters filter 1 field');
    expect((document.getElementById('explore-ds') as HTMLSelectElement).value).toBe('ds1');
    expect(await screen.findByLabelText('Filters filter 1 field')).toHaveValue('region');
    expect(screen.getByLabelText('Filters filter 1 value')).toHaveValue('north');
    await user.click(await screen.findByRole('button', { name: 'Add a row field' }));
    await user.selectOptions(screen.getByLabelText('Rows field 1'), 'region');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(m.run).toHaveBeenCalled());
    expect(m.run.mock.calls[0]![2]).toMatchObject({ filters: [{ column: 'region', op: 'eq', value: 'north' }, { column: 'date', op: 'eq', value: '2026-01-01T10:00' }] });
  });
});
