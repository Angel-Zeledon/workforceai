import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { PrepPreview } from '@/api/dataprep';
import { PrepareData } from './PrepareData';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  preview: vi.fn(),
  create: vi.fn(),
  updateRecipe: vi.fn(),
  derivation: vi.fn(),
  canWrite: { value: true },
}));

vi.mock('@/api/endpoints', () => ({ dataSourcesApi: { list: m.list, get: m.get } }));
vi.mock('@/api/dataprep', () => ({
  dataPrepApi: {
    preview: m.preview,
    create: m.create,
    updateRecipe: m.updateRecipe,
    derivation: m.derivation,
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: m.canWrite.value }),
}));

const sources = [
  { id: 'd1', name: 'orders.csv', kind: 'csv_upload', config: { rows: 4, columns: ['order_id', 'cust', 'amount'] } },
  { id: 'd2', name: 'customers.csv', kind: 'csv_upload', config: { rows: 3, columns: ['id', 'name'] } },
  { id: 'd3', name: 'pg', kind: 'postgres', config: {} },
];

const goodPreview: PrepPreview = {
  steps: [
    {
      id: 's1',
      op: 'sort',
      source: 'orders',
      rows_in: 4,
      rows_out: 3,
      columns: [
        { name: 'order_id', type: 'number' },
        { name: 'amount', type: 'number' },
      ],
      preview: [{ order_id: 1, amount: 5 }],
      warnings: [],
      seconds: 0,
      error: null,
    },
  ],
  warnings: [],
  error: null,
  inputs: { orders: { name: 'orders.csv', total_rows: 4, used_rows: 4, sampled: false } },
  sampled: false,
  rows: 3,
  columns: [
    { name: 'order_id', type: 'number' },
    { name: 'amount', type: 'number' },
  ],
};

function renderPage(path = '/workspaces/ws-1/prepare') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/prepare" element={<PrepareData />} />
          <Route path="/workspaces/:wsId/prepare/:dataSourceId" element={<PrepareData />} />
          <Route path="/workspaces/:wsId/datasets/:id" element={<p>dataset page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function addOrders() {
  const pick = await screen.findByRole('combobox', { name: /add a dataset|añadir un dataset/i });
  await userEvent.selectOptions(pick, 'd1');
}

async function addSortStep() {
  await userEvent.click(await screen.findByRole('button', { name: /^sort$|^ordenar$/i }));
  await userEvent.selectOptions(screen.getByRole('combobox', { name: /^column$|^columna$/i }), 'amount');
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.list.mockResolvedValue(sources);
  m.preview.mockResolvedValue(goodPreview);
  m.create.mockResolvedValue({ id: 'new1' });
});

describe('PrepareData', () => {
  it('offers only file datasets, and names each one by a short alias', async () => {
    renderPage();
    const pick = await screen.findByRole('combobox', { name: /add a dataset|añadir un dataset/i });
    const options = within(pick).getAllByRole('option').map((o) => o.textContent);
    expect(options).toContain('orders.csv');
    expect(options).not.toContain('pg');
    await userEvent.selectOptions(pick, 'd1');
    expect(await screen.findByText(/called orders|se llama orders/i)).toBeInTheDocument();
  });

  it('says what to do when there is no data', async () => {
    m.list.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText(/no dataset to prepare yet|aún no hay datasets/i)).toBeInTheDocument();
  });

  it('adds a step, asks to fill it in, then previews rows in and out', async () => {
    renderPage();
    await addOrders();
    await userEvent.click(await screen.findByRole('button', { name: /^sort$|^ordenar$/i }));
    expect(screen.getByText(/fill in this step|completa este paso/i)).toBeInTheDocument();
    expect(m.preview).not.toHaveBeenCalled();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /^column$|^columna$/i }), 'amount');
    await waitFor(() => expect(m.preview).toHaveBeenCalled(), { timeout: 3000 });
    const sent = m.preview.mock.calls[0]![1];
    expect(sent.steps[0]).toMatchObject({ op: 'sort', source: 'orders' });
    expect((await screen.findAllByText(/4 → 3/)).length).toBeGreaterThan(0);
    expect(await screen.findByText(/3 rows, 2 columns|3 filas, 2 columnas/i)).toBeInTheDocument();
  });

  it('shows leak and join warnings in plain words', async () => {
    m.preview.mockResolvedValue({
      ...goodPreview,
      warnings: [
        { code: 'leak_target_aggregate', severity: 'warning', params: { column: 'churned', fn: 'mean' }, step: 's1' },
      ],
      steps: [
        {
          ...goodPreview.steps[0]!,
          warnings: [{ code: 'join_rows_multiplied', severity: 'warning', params: { rows_in: 5, rows_out: 6 }, step: 's1' }],
        },
      ],
    } satisfies PrepPreview);
    renderPage();
    await addOrders();
    await addSortStep();
    expect(await screen.findByText(/leak risk|riesgo de fuga/i, undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getAllByText(/5 rows into 6|5 filas en 6/i).length).toBeGreaterThan(0);
  });

  it('shows a coded step error localized', async () => {
    const error = { code: 'dataprep_unknown_column', message: 'x', params: { column: 'zzz', step: 's1' }, step: 's1' };
    m.preview.mockResolvedValue({
      ...goodPreview,
      rows: null,
      columns: [],
      error,
      steps: [{ ...goodPreview.steps[0]!, error }],
    } satisfies PrepPreview);
    renderPage();
    await addOrders();
    await addSortStep();
    expect((await screen.findAllByText(/zzz/, undefined, { timeout: 3000 })).length).toBeGreaterThan(0);
  });

  it('creates the dataset with the recipe and goes to its page', async () => {
    renderPage();
    await addOrders();
    await addSortStep();
    const create = await screen.findByRole('button', { name: /create dataset|crear dataset/i });
    expect(create).toBeDisabled(); // needs a name
    await userEvent.type(
      screen.getByRole('textbox', { name: /name of the new dataset|nombre del dataset nuevo/i }),
      'Orders clean',
    );
    await waitFor(() => expect(create).toBeEnabled(), { timeout: 3000 });
    await userEvent.click(create);
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    const [ws, body] = m.create.mock.calls[0]!;
    expect(ws).toBe('ws-1');
    expect(body).toMatchObject({ name: 'Orders clean', auto_recompute: false });
    expect(body.recipe.inputs).toEqual([{ alias: 'orders', data_source_id: 'd1' }]);
    expect(await screen.findByText('dataset page')).toBeInTheDocument();
  });

  it('read-only roles cannot add steps or save', async () => {
    m.canWrite.value = false;
    renderPage();
    const pick = await screen.findByRole('combobox', { name: /add a dataset|añadir un dataset/i });
    expect(pick).toBeDisabled();
    expect(screen.queryByRole('button', { name: /^sort$|^ordenar$/i })).toBeNull();
  });

  it('editing loads the stored recipe', async () => {
    m.get.mockResolvedValue({ id: 'x1', name: 'Joined', kind: 'derived', config: {} });
    m.derivation.mockResolvedValue({
      derived: true,
      status: 'ready',
      stale: true,
      auto_recompute: true,
      recipe: {
        version: 1,
        target: null,
        inputs: [{ alias: 'orders', data_source_id: 'd1' }],
        steps: [{ id: 's1', op: 'sort', source: 'orders', by: [{ column: 'amount', ascending: true }] }],
      },
      dependents: [],
      upstream: [],
    });
    renderPage('/workspaces/ws-1/prepare/x1');
    expect(await screen.findByText(/prepare data: joined|preparar datos: joined/i)).toBeInTheDocument();
    expect(await screen.findByTestId('prep-step-s1')).toBeInTheDocument();
    expect(screen.getByText(/has changed|ha cambiado/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /save and rebuild|guardar y reconstruir/i })).toBeInTheDocument();
  });
});
