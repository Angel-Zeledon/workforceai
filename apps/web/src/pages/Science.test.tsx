import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Science } from './Science';

const m = vi.hoisted(() => ({
  catalog: vi.fn(),
  limits: vi.fn(),
  run: vi.fn(),
  runs: vi.fn(),
  sweeps: vi.fn(),
  reports: vi.fn(),
  canWrite: true,
}));
vi.mock('@/api/science', async (orig) => ({
  ...(await orig<typeof import('@/api/science')>()),
  scienceApi: {
    catalog: () => m.catalog(),
    limits: (...a: unknown[]) => m.limits(...a),
    run: (...a: unknown[]) => m.run(...a),
    runs: (...a: unknown[]) => m.runs(...a),
    sweeps: (...a: unknown[]) => m.sweeps(...a),
    reports: (...a: unknown[]) => m.reports(...a),
    datasetColumns: vi.fn().mockResolvedValue({ columns: [], rows: 0 }),
    latex: vi.fn().mockResolvedValue({ mathml: '' }),
  },
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
  projectsApi: { list: vi.fn().mockResolvedValue([{ id: 'p1', name: 'Lab' }]) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite, isAdmin: false }),
}));

const b = (en: string, es: string) => ({ en, es });
const CATALOG = {
  areas: [
    { id: 'stats', title: b('Statistics', 'Estadística'), help: b('Tests and models.', 'Pruebas y modelos.') },
    { id: 'cas', title: b('Symbolic math', 'Matemática simbólica'), help: b('Algebra.', 'Álgebra.') },
  ],
  tools: [
    {
      id: 'stats.ttest',
      area: 'stats',
      title: b('t-test', 'Prueba t'),
      summary: b('Compare two means.', 'Compara dos medias.'),
      params: [
        { name: 'data', kind: 'table', label: b('Data', 'Datos'), help: b('Your table.', 'Tu tabla.'), required: true },
        { name: 'value', kind: 'column', label: b('Value column', 'Columna de valores'), help: b('Numbers to compare.', 'Números a comparar.'), table_param: 'data', required: true },
        { name: 'alpha', kind: 'number', label: b('Alpha', 'Alfa'), help: b('Significance level.', 'Nivel de significación.'), default: 0.05, min: 0, max: 1 },
        { name: 'paired', kind: 'bool', label: b('Paired', 'Pareada'), help: b('Same subjects twice.', 'Mismos sujetos dos veces.') },
        { name: 'formula', kind: 'expression', label: b('Formula', 'Fórmula'), help: b('Model formula.', 'Fórmula del modelo.') },
      ],
      example: { data: { columns: { x: [1, 2, 3], y: [2, 3, 5] } }, value: 'x', alpha: 0.1 },
    },
    { id: 'cas.simplify', area: 'cas', title: b('Simplify', 'Simplificar'), summary: b('Simplify an expression.', 'Simplifica una expresión.'), params: [], example: {} },
  ],
  optional: { rdkit: true },
};
const RUN = {
  id: 'r1',
  workspace_id: 'w1',
  tool: 'stats.ttest',
  area: 'stats',
  name: null,
  params: { alpha: 0.1 },
  status: 'succeeded',
  duration_ms: 12,
  result: { blocks: [{ type: 'scalars', title: 'Result', items: [{ label: 't', value: 2.5 }] }], metrics: { t: 2.5 }, warnings: [] },
  tracking_run_id: null,
  created_by: null,
  created_at: '2026-12-14T10:00:00Z',
};

function renderPage(path = '/workspaces/w1/science') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/science" element={<Science />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Science', () => {
  beforeEach(() => {
    Object.values(m).forEach((f) => typeof f === 'function' && 'mockReset' in f && f.mockReset());
    m.canWrite = true;
    m.catalog.mockResolvedValue(CATALOG);
    m.limits.mockResolvedValue({ seconds: 20, max_seconds: 20, sweep_points: 30, sweep_points_ceiling: 30, saved_reports: 3, saved_reports_used: 1, history_keep: 50, max_input_mb: 8, max_rows: 1000 });
    m.runs.mockResolvedValue({ items: [], total: 0 });
    m.sweeps.mockResolvedValue({ items: [], total: 0 });
    m.reports.mockResolvedValue({ items: [], total: 0 });
  });

  it('renders the areas, the tabs and the evaluation caps', async () => {
    renderPage();
    const rail = await screen.findByTestId('science-rail');
    expect(within(rail).getByRole('button', { name: 'Statistics' })).toBeInTheDocument();
    expect(within(rail).getByRole('button', { name: 'Symbolic math' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'History' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Sweeps' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Reports' })).toBeInTheDocument();
    const caps = await screen.findByTestId('science-caps');
    expect(caps).toHaveTextContent('20 s per run');
    expect(caps).toHaveTextContent('30 points per sweep');
    expect(caps).toHaveTextContent('1 of 3 saved reports');
  });

  it('selecting a tool renders its generated fields, each with a (?) tip', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: 't-test' }));
    expect(await screen.findByLabelText(/^Alpha/)).toHaveValue('0.05');
    for (const label of ['Data', 'Value column', 'Alpha', 'Paired', 'Formula']) {
      expect(screen.getByRole('button', { name: `About ${label}` }), label).toBeInTheDocument();
    }
    expect(screen.getByText('formula syntax')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Fill example' }));
    expect(screen.getByLabelText(/^Alpha/)).toHaveValue('0.1');
  });

  it('validates, runs with the typed params and shows the result', async () => {
    const user = userEvent.setup();
    m.run.mockResolvedValue(RUN);
    renderPage('/workspaces/w1/science?area=stats&tool=stats.ttest');
    await user.click(await screen.findByRole('button', { name: 'Run' }));
    expect(m.run).not.toHaveBeenCalled();
    expect(screen.getAllByText('This field is required.').length).toBeGreaterThan(0);

    await user.click(screen.getByRole('button', { name: 'Fill example' }));
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(m.run).toHaveBeenCalled());
    expect(m.run.mock.calls[0]![0]).toBe('w1');
    expect(m.run.mock.calls[0]![1]).toMatchObject({ tool: 'stats.ttest', params: { data: { columns: { x: [1, 2, 3], y: [2, 3, 5] } }, value: 'x', alpha: 0.1 } });
    expect(await screen.findByTestId('block-scalars')).toHaveTextContent('2.5');
    expect(screen.getByRole('button', { name: 'Download result JSON' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sweep this' })).toBeInTheDocument();
  });

  it('shows the coded error text when a run fails', async () => {
    const user = userEvent.setup();
    m.run.mockRejectedValue({
      isAxiosError: true,
      response: { status: 400, data: { detail: 'x', code: 'science_bad_input', params: { detail: 'Column y has no numbers.', detail_es: 'La columna y no tiene números.' } } },
    });
    renderPage('/workspaces/w1/science?area=stats&tool=stats.ttest');
    await user.click(await screen.findByRole('button', { name: 'Fill example' }));
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByTestId('run-error')).toHaveTextContent('Column y has no numbers.');
  });

  it('read-only roles see no Run button', async () => {
    m.canWrite = false;
    renderPage('/workspaces/w1/science?area=stats&tool=stats.ttest');
    expect(await screen.findByText(/your role is read-only/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Run' })).toBeNull();
  });

  it('History shows its empty state', async () => {
    renderPage('/workspaces/w1/science?tab=history');
    expect(await screen.findByText('No runs yet')).toBeInTheDocument();
  });

  it('Reports shows the cap and disables creating at the cap', async () => {
    m.limits.mockResolvedValue({ seconds: 20, max_seconds: 20, sweep_points: 30, sweep_points_ceiling: 30, saved_reports: 1, saved_reports_used: 1, history_keep: 50, max_input_mb: 8, max_rows: 1000 });
    m.reports.mockResolvedValue({ items: [{ id: 'rp1', name: 'Lab 1', updated_at: '2026-12-14T10:00:00Z', blocks_count: 2 }], total: 1 });
    renderPage('/workspaces/w1/science?tab=reports');
    expect(await screen.findByText('Lab 1')).toBeInTheDocument();
    expect(screen.getByTestId('reports-cap')).toHaveTextContent('1 of 1 reports');
    expect(screen.getByRole('button', { name: 'Create report' })).toBeDisabled();
  });

  it('Sweeps shows the estimated points against the cap', async () => {
    const user = userEvent.setup();
    renderPage('/workspaces/w1/science?tab=sweeps');
    await user.click(await screen.findByRole('button', { name: 'Add a parameter' }));
    await user.selectOptions(screen.getByLabelText('Parameter'), 'alpha');
    await user.selectOptions(screen.getByLabelText('How'), 'linear');
    await user.type(screen.getByLabelText('From'), '0.01');
    await user.type(screen.getByLabelText('To'), '0.1');
    const steps = screen.getByLabelText('Steps');
    await user.clear(steps);
    await user.type(steps, '40');
    expect(screen.getByTestId('sweep-estimate')).toHaveTextContent('about 40 points; the limit is 30');
    expect(screen.getByRole('button', { name: 'Start sweep' })).toBeDisabled();
  });
});
