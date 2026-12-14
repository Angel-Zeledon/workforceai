import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/semantic', () => ({
  semanticApi: { list: vi.fn(), get: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn(), validate: vi.fn(), query: vi.fn(), importMetrics: vi.fn(), vocabulary: vi.fn(), askSchema: vi.fn(), ask: vi.fn() },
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

const ASK_SCHEMA = {
  columns: [
    { name: 'total', kind: 'numeric', distinct: 40 },
    { name: 'created_at', kind: 'datetime', distinct: 30 },
    { name: 'region', kind: 'categorical', distinct: 4 },
  ],
  operators: { numeric: ['eq', 'gt'], categorical: ['eq', 'in'], boolean: ['eq'], datetime: ['eq', 'between'] },
  limits: { max_filters: 8 },
  metrics: [{ slug: 'net_rev', name: 'Net revenue', version: 2, unit: null, currency: null, approved_by: 'ana' }],
};
const ASK_VOCAB = (llm: boolean) => ({
  entities: [{ key: 'orders', label: 'Orders', columns: [{ name: 'total', role: 'measure' as const, label: null }] }],
  measures: [{ key: 'revenue', label: 'Revenue', unit: 'money' as const, description: null, formula: null }],
  hierarchies: [],
  llm_available: llm,
  max_question_chars: 300,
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
  vi.mocked(askDataApi.schema).mockResolvedValue(ASK_SCHEMA as never);
  vi.mocked(semanticApi.validate).mockResolvedValue({ spec } as never);
  vi.mocked(semanticApi.vocabulary).mockResolvedValue({ roles: ['dimension', 'measure', 'date', 'key'] } as never);
  vi.mocked(semanticApi.askSchema).mockResolvedValue(ASK_VOCAB(false));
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
    expect(await screen.findByRole('cell', { name: '2025-01' })).toBeInTheDocument();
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

async function openEditor() {
  vi.mocked(semanticApi.list).mockResolvedValue({ items: [model()], can_write: true, max_models: null });
  vi.mocked(semanticApi.get).mockResolvedValue(model());
  vi.mocked(semanticApi.update).mockResolvedValue(model({ current_version: 4 }));
  setup();
  await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
  await screen.findByText('Model: Sales model');
}

describe('column roles editor', () => {
  it('sets roles, labels and hidden columns and saves a spec the server can validate', async () => {
    await openEditor();
    await userEvent.click(screen.getByText(/Columns of Orders/));
    await userEvent.click(await screen.findByRole('button', { name: 'Set column roles' }));
    // A categorical column cannot be a measure; the date column offers date.
    const region = await screen.findByLabelText('Role of region');
    expect(Array.from(region.querySelectorAll('option')).map((o) => o.value)).toEqual(['dimension', 'key']);
    expect(Array.from(screen.getByLabelText('Role of created_at').querySelectorAll('option')).map((o) => o.value)).toContain('date');
    await userEvent.selectOptions(region, 'key');
    await userEvent.selectOptions(screen.getByLabelText('Role of total'), 'dimension');
    await userEvent.type(screen.getByLabelText('Label of region'), 'Sales region');
    await userEvent.click(screen.getByLabelText('Hide created_at'));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved as version 4.');
    const sent = vi.mocked(semanticApi.update).mock.calls[0]![2].spec!;
    expect(sent.entities[0]!.columns).toEqual([
      { name: 'total', role: 'dimension', label: null, hidden: false },
      { name: 'created_at', role: 'date', label: null, hidden: true },
      { name: 'region', role: 'key', label: 'Sales region', hidden: false },
    ]);
    // The same spec was checked first.
    expect(semanticApi.validate).toHaveBeenCalledWith('ws-1', expect.objectContaining({ entities: sent.entities }));
  });

  it('does not save when the check refuses the spec, and shows its message', async () => {
    await openEditor();
    vi.mocked(semanticApi.validate).mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 422, data: { code: 'role_mismatch', params: { entity: 'orders', column: 'region', role: 'measure' }, detail: 'x' } } }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(semanticApi.update).not.toHaveBeenCalled();
  });
});

describe('measure editor', () => {
  it('edits measure filters in the Ask-your-data grammar', async () => {
    await openEditor();
    await userEvent.click(await screen.findByRole('button', { name: 'Add a filter' }));
    await userEvent.selectOptions(screen.getByLabelText('Count only rows where filter 1 field'), 'total');
    await userEvent.selectOptions(screen.getByLabelText('Count only rows where filter 1 condition'), 'gt');
    await userEvent.type(screen.getByLabelText('Count only rows where filter 1 value'), '100');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved as version 4.');
    expect(vi.mocked(semanticApi.update).mock.calls[0]![2].spec!.measures[0]!.filters).toEqual([{ column: 'total', op: 'gt', value: 100 }]);
  });

  it('picks a governed metric from the approved ones, and sets currency and decimals', async () => {
    await openEditor();
    await userEvent.selectOptions(screen.getByLabelText('Type', { selector: '#m-kind-0' }), 'metric');
    await userEvent.selectOptions(await screen.findByLabelText('Metric key'), 'net_rev');
    await userEvent.type(screen.getByLabelText('Currency'), 'eur');
    await userEvent.type(screen.getByLabelText('Decimals'), '1');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved as version 4.');
    expect(vi.mocked(semanticApi.update).mock.calls[0]![2].spec!.measures[0]).toMatchObject({ kind: 'metric', metric: 'net_rev', currency: 'EUR', decimals: 1 });
  });
});

describe('preview chart', () => {
  it('draws a line for a date grouping and keeps the table', async () => {
    await openEditor();
    vi.mocked(semanticApi.query).mockResolvedValue({
      columns: [
        { key: 'orders.created_at@month', label: 'Month', role: 'date' },
        { key: 'revenue', label: 'Revenue', role: 'measure', unit: 'money' },
      ],
      rows: [['2025-01', 300], ['2025-02', 450]],
      row_count: 2, truncated: false, warnings: [],
      explain: { paths: {}, leaves: 1, time_axis: null, windows: [], metrics: [], rows_touched: 5 },
    });
    await userEvent.click(screen.getByLabelText('Revenue', { selector: 'input[type=checkbox]' }));
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByTestId('semantic-chart')).toBeInTheDocument();
    expect(screen.getByRole('img')).toHaveAccessibleName(/Lines chart/);
    expect(screen.getByRole('cell', { name: '2025-02' })).toBeInTheDocument();
  });

  it('shows the table only when there is no grouping', async () => {
    await openEditor();
    vi.mocked(semanticApi.query).mockResolvedValue({
      columns: [{ key: 'revenue', label: 'Revenue', role: 'measure' }],
      rows: [[750]], row_count: 1, truncated: false, warnings: [],
      explain: { paths: {}, leaves: 1, time_axis: null, windows: [], metrics: [], rows_touched: 5 },
    });
    await userEvent.click(screen.getByLabelText('Revenue', { selector: 'input[type=checkbox]' }));
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByTestId('semantic-no-chart')).toBeInTheDocument();
  });
});

describe('ask in words', () => {
  const answer = {
    question: 'revenue by month',
    request: { measures: ['revenue'], dimensions: [{ entity: 'orders', column: 'created_at', level: 'month' as const }], filters: [{ entity: 'orders', column: 'region', op: 'eq', value: 'north' }], limit: 12 },
    result: {
      columns: [{ key: 'm', label: 'Month', role: 'date' as const }, { key: 'revenue', label: 'Revenue', role: 'measure' as const }],
      rows: [['2025-01', 10], ['2025-02', 12]] as Array<Array<string | number | null>>,
      row_count: 2, truncated: false, warnings: [],
      explain: { paths: {}, leaves: 1, time_axis: null, windows: [], metrics: [], rows_touched: 5 },
    },
    summary: 'Revenue grew from 10 to 12.',
    error_code: null,
    model: 'x',
  };

  it('is hidden when no AI model is set up, and points to the guided builder', async () => {
    await openEditor();
    expect(await screen.findByTestId('ask-unavailable')).toHaveTextContent(/No AI model is set up/);
    expect(screen.queryByLabelText('Your question')).not.toBeInTheDocument();
  });

  it('shows the sentence, the readable request, the result, and opens the request in the builder without running it', async () => {
    vi.mocked(semanticApi.askSchema).mockResolvedValue(ASK_VOCAB(true));
    vi.mocked(semanticApi.ask).mockResolvedValue(answer as never);
    await openEditor();
    await userEvent.type(await screen.findByLabelText('Your question'), 'revenue by month');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    expect(semanticApi.ask).toHaveBeenCalledWith('ws-1', 'sm1', 'revenue by month');
    expect(await screen.findByText('Revenue grew from 10 to 12.')).toBeInTheDocument();
    expect(screen.getByText('Grouped by: orders.created_at (month)')).toBeInTheDocument();
    expect(screen.getByText('Filters: orders.region eq north')).toBeInTheDocument();
    expect(within(screen.getByTestId('ask-answer')).getByTestId('semantic-chart')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Open in the builder' }));
    expect(semanticApi.query).not.toHaveBeenCalled();
    expect(semanticApi.update).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Revenue', { selector: 'input[type=checkbox]' })).toBeChecked();
    expect(screen.getByLabelText('Group by')).toHaveValue('orders|created_at');
    expect(screen.getByTestId('builder-extras')).toHaveTextContent(/1 filter/);
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(semanticApi.query).toHaveBeenCalledWith('ws-1', 'sm1', answer.request));
  });

  it('says so when the model cannot answer', async () => {
    vi.mocked(semanticApi.askSchema).mockResolvedValue(ASK_VOCAB(true));
    vi.mocked(semanticApi.ask).mockResolvedValue({ question: 'q', request: null, result: null, summary: 'There is no churn measure.', error_code: 'ask_unanswerable', model: null });
    await openEditor();
    await userEvent.type(await screen.findByLabelText('Your question'), 'churn?');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByTestId('ask-unanswerable')).toHaveTextContent(/cannot answer that question/);
    expect(screen.getByText('There is no churn measure.')).toBeInTheDocument();
  });

  it('shows the coded error of a failed call', async () => {
    vi.mocked(semanticApi.askSchema).mockResolvedValue(ASK_VOCAB(true));
    vi.mocked(semanticApi.ask).mockRejectedValue(Object.assign(new Error('x'), { response: { status: 502, data: { code: 'ask_llm_failed', params: {}, detail: 'x' } } }));
    await openEditor();
    await userEvent.type(await screen.findByLabelText('Your question'), 'anything');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/AI model call failed/);
  });

  it('turns into the guided-builder note when the server says no model is configured', async () => {
    vi.mocked(semanticApi.askSchema).mockResolvedValue(ASK_VOCAB(true));
    vi.mocked(semanticApi.ask).mockRejectedValue(Object.assign(new Error('x'), { response: { status: 409, data: { code: 'ask_llm_unavailable', params: {}, detail: 'x' } } }));
    await openEditor();
    await userEvent.type(await screen.findByLabelText('Your question'), 'anything');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByTestId('ask-unavailable')).toBeInTheDocument();
    expect(screen.queryByLabelText('Your question')).not.toBeInTheDocument();
  });
});
