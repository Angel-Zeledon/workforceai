import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/semantic', () => ({
  semanticApi: { list: vi.fn(), get: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn(), validate: vi.fn(), query: vi.fn(), importMetrics: vi.fn(), vocabulary: vi.fn() },
}));
vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: vi.fn() },
  askDataApi: { schema: vi.fn() },
}));

import { askDataApi, dataSourcesApi } from '@/api/endpoints';
import { semanticApi } from '@/api/semantic';
import type { SemanticModel, SemanticSpec } from '@/api/semantic';
import { SemanticModels, keyFrom } from '@/pages/SemanticModels';

const spec: SemanticSpec = {
  entities: [{ key: 'orders', label: 'Orders', data_source_id: 'ds-1' }],
  relationships: [],
  measures: [{ key: 'revenue', label: 'Revenue', kind: 'aggregate', agg: 'sum', entity: 'orders', expression: 'total', unit: 'money' }],
  hierarchies: [],
};
const model = (over: Partial<SemanticModel> = {}): SemanticModel => ({
  id: 'sm1', workspace_id: 'ws-1', slug: 'sales', name: 'Sales model', description: 'Orders and customers',
  current_version: 3, created_by: 'Ana', created_at: null, updated_at: null,
  counts: { entities: 1, relationships: 0, measures: 1, hierarchies: 0 }, spec, versions: [], ...over,
});

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/semantic']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/semantic" element={<SemanticModels />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(dataSourcesApi.list).mockResolvedValue([{ id: 'ds-1', name: 'orders.csv' }] as never);
  vi.mocked(askDataApi.schema).mockResolvedValue({
    columns: [{ name: 'total', kind: 'numeric' }, { name: 'created_at', kind: 'datetime' }],
  } as never);
});

describe('keyFrom', () => {
  it('makes a server-valid key and avoids taken ones', () => {
    expect(keyFrom('Net Sales (EUR)', [])).toBe('net_sales_eur');
    expect(keyFrom('2025 plan', [])).toBe('x_2025_plan');
    expect(keyFrom('table', ['table', 'table_2'])).toBe('table_3');
  });
});

describe('<SemanticModels>', () => {
  it('lists models with their counts and offers help on the title', async () => {
    vi.mocked(semanticApi.list).mockResolvedValue({ items: [model()], can_write: true, max_models: 5 });
    setup();
    expect(await screen.findByText('Sales model')).toBeInTheDocument();
    expect(screen.getByText('Version 3')).toBeInTheDocument();
    expect(screen.getByText(/Tables: 1/)).toBeInTheDocument();
    expect(screen.getByText(/up to 5 models/)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /Semantic model/ }).length).toBeGreaterThan(0);
  });

  it('a viewer can open a model but not change it', async () => {
    vi.mocked(semanticApi.list).mockResolvedValue({ items: [model()], can_write: false, max_models: null });
    setup();
    expect(await screen.findByText(/Only editors and admins can change them/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New model' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open' })).toBeInTheDocument();
  });

  it('edits a model, saves a new version and previews a query', async () => {
    vi.mocked(semanticApi.list).mockResolvedValue({ items: [model()], can_write: true, max_models: null });
    vi.mocked(semanticApi.get).mockResolvedValue(model());
    vi.mocked(semanticApi.update).mockResolvedValue(model({ current_version: 4 }));
    vi.mocked(semanticApi.query).mockResolvedValue({
      columns: [
        { key: 'orders.created_at@month', label: 'Orders / created_at (month)', role: 'date' },
        { key: 'revenue', label: 'Revenue', role: 'measure', unit: 'money', currency: 'EUR', decimals: null },
      ],
      rows: [['2025-01', 300], ['2025-02', null]],
      row_count: 2, truncated: false, warnings: [],
      explain: { paths: {}, leaves: 1, time_axis: null, windows: [], metrics: [], rows_touched: 5 },
    });
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    expect(await screen.findByText('Model: Sales model')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Saved as version 4.')).toBeInTheDocument();
    expect(semanticApi.update).toHaveBeenCalledWith('ws-1', 'sm1', expect.objectContaining({ name: 'Sales model', spec }));
    await userEvent.click(screen.getByLabelText('Revenue'));
    await userEvent.selectOptions(await screen.findByLabelText('Group by'), 'orders|created_at');
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() =>
      expect(semanticApi.query).toHaveBeenCalledWith('ws-1', 'sm1', {
        measures: ['revenue'], dimensions: [{ entity: 'orders', column: 'created_at', level: 'month' }], limit: 200,
      }),
    );
    expect(await screen.findByText('2025-01')).toBeInTheDocument();
    expect(screen.getByText(/300 EUR/)).toBeInTheDocument();
    expect(screen.getByText('Rows: 2')).toBeInTheDocument();
  });

  it('shows the coded message when saving fails', async () => {
    vi.mocked(semanticApi.list).mockResolvedValue({ items: [], can_write: true, max_models: null });
    vi.mocked(semanticApi.create).mockRejectedValue(new Error('The measure is not valid.'));
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'New model' }));
    await userEvent.type(screen.getAllByRole('textbox')[0]!, 'My model');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
