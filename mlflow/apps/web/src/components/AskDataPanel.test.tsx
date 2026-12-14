import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { AskSchema, AskTurn } from '@/api/askTypes';
import { AskDataPanel } from './AskDataPanel';

const schemaMock = vi.fn();
const turnsMock = vi.fn();
const askMock = vi.fn();
const runMock = vi.fn();
const removeMock = vi.fn();
const clearMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  askDataApi: {
    schema: (id: string) => schemaMock(id),
    turns: (id: string) => turnsMock(id),
    ask: (id: string, q: string) => askMock(id, q),
    run: (id: string, plan: unknown) => runMock(id, plan),
    removeTurn: (id: string, t: string) => removeMock(id, t),
    clear: (id: string) => clearMock(id),
  },
}));

vi.mock('@/components/PlotlyFigure', () => ({
  PlotlyFigure: ({ ariaLabel }: { ariaLabel?: string }) => <div role="img" aria-label={ariaLabel} />,
}));

const SCHEMA: AskSchema = {
  rows: 1200,
  truncated: false,
  columns: [
    { name: 'date', kind: 'datetime', distinct: 300 },
    { name: 'region', kind: 'categorical', distinct: 4, samples: ['north', 'south'] },
    { name: 'units', kind: 'numeric', distinct: 20 },
  ],
  operators: {
    numeric: ['eq', 'gt', 'gte', 'between', 'is_null'],
    categorical: ['eq', 'ne', 'in', 'contains', 'is_null'],
    boolean: ['eq'],
    datetime: ['eq', 'gte', 'lte'],
  },
  functions: ['count', 'sum', 'mean', 'median', 'min', 'max', 'nunique'],
  date_parts: ['year', 'quarter', 'month', 'day', 'weekday', 'hour'],
  chart_types: ['bar', 'line', 'scatter', 'histogram', 'box'],
  limits: {
    max_filters: 8,
    max_group_by: 3,
    max_aggregations: 6,
    max_rows: 200,
    default_rows: 50,
    max_question_chars: 500,
    max_rows_read: 500000,
  },
  llm_available: true,
  metrics: [],
};

const PLAN = {
  filters: [{ column: 'date', part: 'month', op: 'eq', value: 12 }],
  group_by: [{ column: 'region' }],
  aggregations: [{ fn: 'sum', column: 'units', as: 'total' }],
  sort: [{ by: 'total', direction: 'desc' }],
  limit: 20,
  chart: { type: 'bar', x: 'region', y: 'total' },
} as const;

function turn(over: Partial<AskTurn> = {}): AskTurn {
  return {
    id: 't-1',
    created_at: '2026-11-30T10:00:00Z',
    source: 'llm',
    question: 'Which region sells most in December?',
    plan: PLAN as unknown as AskTurn['plan'],
    result: {
      columns: ['region', 'total'],
      kinds: { region: 'categorical', total: 'numeric' },
      rows: [
        ['north', 420],
        ['south', 310],
      ],
      matched_rows: 124,
      input_rows: 1200,
      truncated_input: false,
      correlation: null,
    },
    summary: 'The north sells the most in December.',
    model: 'claude-x',
    error_code: null,
    figure: { data: [{ type: 'bar' }], layout: {} },
    ...over,
  };
}

function apiError(status: number, code: string, params: Record<string, unknown> = {}) {
  return Object.assign(new Error(code), { response: { status, data: { code, params, detail: code } } });
}

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AskDataPanel dataSourceId="ds-1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  schemaMock.mockResolvedValue(SCHEMA);
  turnsMock.mockResolvedValue([]);
});

describe('<AskDataPanel> with a model', () => {
  it('asks in words and shows the sentence, table, chart and the plan', async () => {
    const user = userEvent.setup();
    askMock.mockResolvedValue(turn());
    renderPanel();
    const box = await screen.findByLabelText('Your question about this data');
    expect(askMock).not.toHaveBeenCalled();
    await user.type(box, 'Which region sells most in December?');
    turnsMock.mockResolvedValue([turn()]);
    await user.click(screen.getByRole('button', { name: 'Ask' }));

    expect(askMock).toHaveBeenCalledWith('ds-1', 'Which region sells most in December?');
    expect(await screen.findByText('The north sells the most in December.')).toBeInTheDocument();
    expect(screen.getByText('420')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Chart of the answer' })).toBeInTheDocument();
    // "How this was computed" lists the plan in words and as JSON.
    expect(screen.getByText('How this was computed')).toBeInTheDocument();
    expect(screen.getByText(/add up units/)).toBeInTheDocument();
    expect(screen.getByText(/grouped by region/)).toBeInTheDocument();
    expect(screen.getByText(/"fn": "sum"/)).toBeInTheDocument();
  });

  it('offers example questions that fill the box', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(await screen.findByRole('button', { name: /relationship between age and churn/i }));
    expect(screen.getByLabelText('Your question about this data')).toHaveValue(
      'Is there a relationship between age and churn?',
    );
  });

  it('shows text from the data or the model as plain text, never as markup', async () => {
    turnsMock.mockResolvedValue([
      turn({ summary: '<img src=x onerror=alert(1)> done', question: '<b>hi</b>' }),
    ]);
    const { container } = renderPanel();
    expect(await screen.findByText('<img src=x onerror=alert(1)> done')).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('b')).toBeNull();
  });

  it('says so when the question cannot be answered', async () => {
    turnsMock.mockResolvedValue([
      turn({ plan: null, result: null, figure: null, error_code: 'ask_unanswerable', summary: 'No weather column.' }),
    ]);
    renderPanel();
    expect(await screen.findByText(/cannot be answered with the columns/)).toBeInTheDocument();
    expect(screen.getByText('No weather column.')).toBeInTheDocument();
  });

  it('shows the server error in words', async () => {
    const user = userEvent.setup();
    askMock.mockRejectedValue(apiError(502, 'ask_llm_failed'));
    renderPanel();
    await user.type(await screen.findByLabelText('Your question about this data'), 'x');
    await user.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/failed/i);
  });

  it('deletes one answer and clears the conversation after confirming', async () => {
    const user = userEvent.setup();
    turnsMock.mockResolvedValue([turn()]);
    removeMock.mockResolvedValue(undefined);
    clearMock.mockResolvedValue(undefined);
    renderPanel();
    await user.click(await screen.findByRole('button', { name: 'Delete this answer' }));
    expect(removeMock).toHaveBeenCalledWith('ds-1', 't-1');

    await user.click(screen.getByRole('button', { name: 'Clear conversation' }));
    const dialog = await screen.findByRole('dialog');
    expect(clearMock).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Clear conversation' }));
    expect(clearMock).toHaveBeenCalledWith('ds-1');
  });

  it('loads a builder-shaped plan back into the builder', async () => {
    const user = userEvent.setup();
    turnsMock.mockResolvedValue([turn()]);
    renderPanel();
    await user.click(await screen.findByText('How this was computed'));
    await user.click(screen.getByRole('button', { name: 'Edit in the builder' }));
    expect(await screen.findByLabelText('Calculate')).toHaveValue('sum');
    expect(screen.getByLabelText('Of column')).toHaveValue('units');
    expect(screen.getByLabelText('Group by')).toHaveValue('region');
  });
  it('says which approved definition the answer used, and who approved it', async () => {
    const metricPlan = { ...PLAN, aggregations: [{ fn: 'metric', metric: 'net_sales', as: 'Net sales' }] };
    turnsMock.mockResolvedValue([
      turn({
        plan: metricPlan as unknown as AskTurn['plan'],
        metric_info: {
          used: [
            { id: 'm1', slug: 'net_sales', name: 'Net sales', version: 2, approved_by: 'Ana', approved_at: null, unit: 'money', currency: 'EUR' },
          ],
          adhoc: false,
          reason: null,
          matched: ['net_sales'],
          defined: 4,
        },
      }),
    ]);
    renderPanel();
    expect(await screen.findByText('Using definition: Net sales (v2, approved by Ana)')).toBeInTheDocument();
    expect(screen.queryByText(/computed directly from the columns/)).not.toBeInTheDocument();
    // The plan steps name the metric and the builder does not take it.
    await userEvent.click(screen.getByText('How this was computed'));
    expect(screen.getByText('the approved metric "net_sales"')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit in the builder' })).not.toBeInTheDocument();
  });

  it('warns when the answer was computed ad hoc', async () => {
    turnsMock.mockResolvedValue([
      turn({
        metric_info: { used: [], adhoc: true, reason: 'matched_not_used', matched: ['net_sales'], defined: 4 },
      }),
    ]);
    renderPanel();
    expect(await screen.findByText(/did not use it, so this number was computed ad hoc/)).toBeInTheDocument();
  });

});

describe('<AskDataPanel> without a model', () => {
  beforeEach(() => {
    schemaMock.mockResolvedValue({ ...SCHEMA, llm_available: false });
  });

  it('hides the question box and runs the guided builder with the same plan format', async () => {
    const user = userEvent.setup();
    runMock.mockResolvedValue(turn({ source: 'builder', question: null, summary: null, model: null }));
    renderPanel();
    expect(await screen.findByText(/No AI model is set up/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Your question about this data')).toBeNull();

    const run = screen.getByRole('button', { name: 'Show the answer' });
    await user.selectOptions(screen.getByLabelText('Calculate'), 'sum');
    expect(run).toBeDisabled(); // a total needs a column
    await user.selectOptions(screen.getByLabelText('Of column'), 'units');
    await user.selectOptions(screen.getByLabelText('Group by'), 'region');
    await user.selectOptions(screen.getByLabelText('Chart'), 'bar');
    await user.click(screen.getByRole('button', { name: 'Add a filter' }));
    const filter = screen.getByTestId('ask-filter');
    await user.selectOptions(within(filter).getByLabelText('Filter column'), 'units');
    expect(run).toBeDisabled(); // the filter has no value yet
    await user.type(within(filter).getByLabelText('Value'), '5');
    expect(run).toBeEnabled();
    await user.click(run);

    expect(runMock).toHaveBeenCalledTimes(1);
    expect(runMock.mock.calls[0][1]).toEqual({
      filters: [{ column: 'units', op: 'gte', value: 5 }],
      aggregations: [{ fn: 'sum', column: 'units', as: 'result' }],
      group_by: [{ column: 'region' }],
      sort: [{ by: 'result', direction: 'desc' }],
      limit: 20,
      chart: { type: 'bar' },
    });
    expect(askMock).not.toHaveBeenCalled();
  });

  it('shows a plan error from the server', async () => {
    const user = userEvent.setup();
    runMock.mockRejectedValue(apiError(422, 'ask_plan_unknown_column', { column: 'salary' }));
    renderPanel();
    await screen.findByText(/No AI model is set up/);
    await user.click(screen.getByRole('button', { name: 'Show the answer' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/not in the data/);
  });
});

describe('<AskDataPanel> loading failure', () => {
  it('offers a retry', async () => {
    schemaMock.mockRejectedValueOnce(new Error('boom'));
    renderPanel();
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /try again|retry/i })).toBeInTheDocument();
  });
});

describe('<AskDataPanel> through a semantic model', () => {
  function renderRouted() {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/workspaces/w1/datasets/ds-1']}>
          <Routes>
            <Route path="/workspaces/:wsId/datasets/:id" element={<AskDataPanel dataSourceId="ds-1" />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it('links to the semantic models that read the data source', async () => {
    schemaMock.mockResolvedValue({ ...SCHEMA, semantic_models: [{ id: 'sm1', name: 'Sales model' }] });
    renderRouted();
    const box = await screen.findByTestId('ask-through-model');
    expect(within(box).getByText('Ask through a semantic model:')).toBeInTheDocument();
    expect(within(box).getByRole('link', { name: 'Sales model' })).toHaveAttribute('href', '/workspaces/w1/semantic-models?model=sm1');
  });

  it('shows nothing extra when no model reads it', async () => {
    schemaMock.mockResolvedValue({ ...SCHEMA, semantic_models: [] });
    renderRouted();
    await screen.findByLabelText('Your question about this data');
    expect(screen.queryByTestId('ask-through-model')).not.toBeInTheDocument();
  });
});
