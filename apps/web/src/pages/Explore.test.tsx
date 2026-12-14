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
  remove: vi.fn(),
  canWrite: true,
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dataSourcesApi: { list: (...a: unknown[]) => m.sources(...a) },
}));
vi.mock('@/api/pivot', async (orig) => ({
  ...(await orig<typeof import('@/api/pivot')>()),
  pivotApi: {
    schema: (...a: unknown[]) => m.schema(...a),
    run: (...a: unknown[]) => m.run(...a),
    list: (...a: unknown[]) => m.list(...a),
    create: (...a: unknown[]) => m.create(...a),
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
    header_levels: [
      [
        { label: 'rows', span: 1, measure: true },
        { label: 'Total', span: 1, total: true },
      ].slice(0, 1),
    ],
    leaves: [{ id: 'total|0', measure: 'rows', total: true }],
    rows: [
      { type: 'data', keys: ['north'], specials: [null], cells: [30] },
      { type: 'data', keys: ['other-ish'], specials: ['other'], cells: [12] },
      { type: 'total', keys: [], cells: [42] },
    ],
    measures: [{ alias: 'rows', fn: 'count', percent: false, value: 'number' }],
    chart: { x: [], x_kind: 'category', series: [], suggested: 'bar', truncated_series: false },
    meta: { input_rows: 120, matched_rows: 120, truncated_input: true, elapsed_ms: 3, cells: 3, metrics: [] },
  },
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/explore']}>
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
    await user.click(await screen.findByRole('button', { name: /Weekly/ }));
    await waitFor(() => expect(m.run).toHaveBeenCalled());
    expect(m.run.mock.calls[0]![2]).toMatchObject({ rows: [{ column: 'region' }] });
    expect(await screen.findByLabelText('Rows field 1')).toHaveValue('region');
  });
});
