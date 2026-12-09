import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';
import { expectNoRawLiterals, renderPseudo } from '@/i18n/testing';
import { readStartProgress } from '@/components/start/startProgress';
import { StartFlow } from './StartFlow';

const m = vi.hoisted(() => ({
  agency: vi.fn(),
  runGet: vi.fn(),
  trials: vi.fn(),
  templates: vi.fn(),
  use: vi.fn(),
  download: vi.fn(),
  example: vi.fn(),
  sources: vi.fn(),
  recommendations: vi.fn(),
  dsList: vi.fn(),
  dsRefresh: vi.fn(),
  projectCreate: vi.fn(),
  specCreate: vi.fn(),
  execute: vi.fn(),
  recCreate: vi.fn(),
  register: vi.fn(),
  doctor: vi.fn(),
  access: { canWrite: true, isAdmin: true },
}));

vi.mock('@/api/endpoints', () => ({
  agencyApi: { overview: m.agency },
  runsApi: { get: m.runGet, trials: m.trials },
  useCaseTemplatesApi: { list: m.templates, use: m.use, downloadTemplate: m.download },
  customersApi: { example: m.example },
  dataSourcesApi: { list: m.sources, recommendations: m.recommendations },
  datasetsApi: { list: m.dsList, refresh: m.dsRefresh },
  projectsApi: { create: m.projectCreate },
  pipelineSpecsApi: { create: m.specCreate, execute: m.execute },
  recommendersApi: { create: m.recCreate },
  sampleDatasetsApi: { register: m.register },
}));
vi.mock('@/api/doctor', () => ({
  doctorApi: { check: m.doctor },
  doctorKey: (id: string, target?: string | null, task?: string | null) => ['data-sources', id, 'doctor', target, task],
}));
vi.mock('@/components/doctor/DataDoctor', () => ({ DataDoctor: () => <div data-testid="doctor" /> }));
vi.mock('@/components/AddDataDialog', () => ({ AddDataDialog: () => null }));
vi.mock('@/api/downloads', () => ({ saveBlob: vi.fn() }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => m.access }));

const INVOICES = {
  id: 'invoice-late-payment',
  title: 'Late B2B invoices',
  task: 'classification',
  target: 'retraso_mas_30d',
  minutes: 2,
  preprocessing: [],
  columns: [
    { name: 'factura_id', role: 'id', kind: 'text', meaning: '' },
    { name: 'retraso_mas_30d', role: 'target', kind: 'binary', meaning: '' },
  ],
  model_selection: { mode: 'compare', sort: 'AUC' },
};

const LEADS = {
  id: 'lead-scoring',
  title: 'Lead scoring',
  task: 'classification',
  target: 'convertido',
  minutes: 2,
  preprocessing: [],
  columns: [
    { name: 'id_lead', role: 'id', kind: 'text', meaning: '' },
    { name: 'convertido', role: 'target', kind: 'binary', meaning: '' },
  ],
  model_selection: { mode: 'compare', sort: 'AUC' },
};

const CAMPAIGN_COLUMNS = [
  'id_cliente',
  'region',
  'canal',
  'meses_como_cliente',
  'pedidos_12m',
  'gasto_12m',
  'dias_desde_ultima_compra',
  'cupones_usados_12m',
  'recibio_oferta',
  'compro',
];

function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname + loc.search}</p>;
}

function wrap(url: string, children: ReactNode) {
  return (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/start" element={children} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}
const renderAt = (url = '/workspaces/w1/start') => render(wrap(url, <StartFlow />));

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  m.access.canWrite = true;
  m.access.isAdmin = true;
  useAuthStore.setState({ user: { id: 'u1' } as never });
  m.agency.mockResolvedValue({ enabled: false, clients: [], agency: {}, max_clients: 0 });
  m.templates.mockResolvedValue([INVOICES]);
  m.sources.mockResolvedValue([{ id: 'ds1', name: 'invoices.csv', kind: 'csv_upload' }]);
  m.dsList.mockResolvedValue([
    {
      id: 'v1',
      version: 1,
      status: 'active',
      schema_json: { columns: [{ name: 'invoice_no' }, { name: 'amount' }, { name: 'paid_late' }] },
    },
  ]);
  m.recommendations.mockResolvedValue({ recommendations: [] });
  m.doctor.mockResolvedValue({ findings: [] });
  m.runGet.mockResolvedValue({ id: 'run1', status: 'succeeded' });
  m.trials.mockResolvedValue({ items: [{ id: 't1', is_best: true, status: 'succeeded' }] });
});

describe('StartFlow', () => {
  it('starts with the business questions and remembers the one picked', async () => {
    const user = userEvent.setup();
    renderAt();
    const cards = within(screen.getByRole('list', { name: 'Business questions' }));
    expect(cards.getAllByRole('button')).toHaveLength(8);
    await user.click(cards.getByRole('button', { name: /Which invoices will be paid late\?/ }));
    expect(await screen.findByText('What your data needs')).toBeInTheDocument();
    expect(screen.getByText('Paid late? (yes or no)')).toBeInTheDocument();
    expect(readStartProgress('u1', 'w1')).toEqual({ question: 'invoices' });
    // No agency mode: no client hint.
    expect(screen.queryByText('Setting this up for a client?')).toBeNull();
  });

  it('own table: guesses the columns, then trains the case defaults and opens Impact on the best model', async () => {
    const user = userEvent.setup();
    m.projectCreate.mockResolvedValue({ id: 'p1' });
    m.specCreate.mockResolvedValue({ id: 'spec1' });
    m.execute.mockResolvedValue({ id: 'run1', status: 'queued' });
    renderAt('/workspaces/w1/start?q=invoices');
    await screen.findByRole('option', { name: 'invoices.csv' });
    await user.selectOptions(screen.getByRole('combobox', { name: 'Or use a table already in this workspace' }), 'ds1');
    expect(await screen.findByRole('combobox', { name: 'Paid late? (yes or no)' })).toHaveValue('paid_late');
    expect(screen.getByRole('combobox', { name: 'Row id (kept out of the model)' })).toHaveValue('invoice_no');
    const go = screen.getByRole('button', { name: 'Get my answer' });
    await waitFor(() => expect(go).toBeEnabled());
    await user.click(go);
    await waitFor(() => expect(m.execute).toHaveBeenCalledWith('spec1', {}));
    expect(m.projectCreate).toHaveBeenCalledWith('w1', expect.objectContaining({ name: 'Late invoices' }));
    expect(m.specCreate).toHaveBeenCalledWith(
      'p1',
      expect.objectContaining({
        task: 'classification',
        target_column: 'paid_late',
        dataset_id: 'v1',
        model_selection: { mode: 'compare', sort: 'AUC' },
        steps: [expect.objectContaining({ type: 'drop_columns', columns: ['invoice_no'] })],
      }),
    );
    const open = await screen.findByRole('link', { name: 'See what to do and what it is worth' });
    expect(open).toHaveAttribute('href', '/runs/run1/trials/t1?tab=impact');
    expect(readStartProgress('u1', 'w1')).toMatchObject({ question: 'invoices', runId: 'run1', dataSourceId: 'ds1' });
  });

  it('says in business words what is missing', async () => {
    const user = userEvent.setup();
    m.dsList.mockResolvedValue([
      { id: 'v1', version: 1, status: 'active', schema_json: { columns: [{ name: 'when' }, { name: 'x' }] } },
    ]);
    renderAt('/workspaces/w1/start?q=leave');
    await screen.findByRole('option', { name: 'invoices.csv' });
    await user.selectOptions(screen.getByRole('combobox', { name: 'Or use a table already in this workspace' }), 'ds1');
    expect(
      await screen.findByText(/Still missing: Customer \(id or e-mail\), Date, Amount \(money\)\./),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show who is about to leave' })).toBeDisabled();
  });

  it('customers question: hands the table and columns to My customers', async () => {
    const user = userEvent.setup();
    m.dsList.mockResolvedValue([
      {
        id: 'v1',
        version: 1,
        status: 'active',
        schema_json: { columns: [{ name: 'customer' }, { name: 'date' }, { name: 'amount' }] },
      },
    ]);
    renderAt('/workspaces/w1/start?q=leave');
    await screen.findByRole('option', { name: 'invoices.csv' });
    await user.selectOptions(screen.getByRole('combobox', { name: 'Or use a table already in this workspace' }), 'ds1');
    const go = await screen.findByRole('button', { name: 'Show who is about to leave' });
    await waitFor(() => expect(go).toBeEnabled());
    await user.click(go);
    expect(await screen.findByTestId('where')).toHaveTextContent(
      '/workspaces/w1/customers?source=ds1&tab=watch&customer=customer&date=date&amount=amount',
    );
    expect(readStartProgress('u1', 'w1')).toMatchObject({ question: 'leave', done: true });
  });

  it('example data with the agency hint: the template project goes to the chosen client', async () => {
    const user = userEvent.setup();
    m.agency.mockResolvedValue({
      enabled: true,
      clients: [{ id: 'c1', name: 'Bakery Ltd' }],
      agency: {},
      max_clients: 10,
    });
    m.use.mockResolvedValue({ project_id: 'p9', pipeline_spec_id: 'spec9' });
    m.execute.mockResolvedValue({ id: 'run1', status: 'queued' });
    renderAt('/workspaces/w1/start?q=invoices');
    expect(await screen.findByText('Setting this up for a client?')).toBeInTheDocument();
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Client' }), 'c1');
    await user.click(await screen.findByRole('button', { name: 'Try it with example data' }));
    await waitFor(() =>
      expect(m.use).toHaveBeenCalledWith('w1', 'invoice-late-payment', expect.objectContaining({ client_id: 'c1' })),
    );
    expect(await screen.findByRole('link', { name: 'See what to do and what it is worth' })).toBeInTheDocument();
  });

  it('discount on example data: adds the past campaign, guesses the groups and opens Who it helps', async () => {
    const user = userEvent.setup();
    m.templates.mockResolvedValue([INVOICES, LEADS]);
    const added = { id: 'ds9', name: 'Example campaign (sample data)', kind: 'csv_upload', config: {} };
    m.sources.mockResolvedValueOnce([]).mockResolvedValue([added]);
    m.register.mockResolvedValue({ id: 'ds9', name: 'Example campaign (sample data)', kind: 'csv_upload', config: {} });
    m.dsList.mockResolvedValue([
      { id: 'v9', version: 1, status: 'active', schema_json: { columns: CAMPAIGN_COLUMNS.map((name) => ({ name })) } },
    ]);
    m.projectCreate.mockResolvedValue({ id: 'p1' });
    m.specCreate.mockResolvedValue({ id: 'spec1' });
    m.execute.mockResolvedValue({ id: 'run1', status: 'queued' });
    renderAt('/workspaces/w1/start?q=discount');
    expect(await screen.findByText(/a made-up past campaign/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Try it with example data' }));
    await waitFor(() =>
      expect(m.register).toHaveBeenCalledWith('w1', 'caso_campana', 'Example campaign (sample data)'),
    );
    // "cupones_usados_12m" mentions coupons but is a count: the group is "recibio_oferta".
    expect(await screen.findByRole('combobox', { name: 'Got the offer? (yes or no)' })).toHaveValue('recibio_oferta');
    expect(screen.getByRole('combobox', { name: 'Bought? (yes or no)' })).toHaveValue('compro');
    const go = screen.getByRole('button', { name: 'Get my answer' });
    await waitFor(() => expect(go).toBeEnabled());
    await user.click(go);
    await waitFor(() => expect(m.execute).toHaveBeenCalledWith('spec1', {}));
    expect(m.specCreate).toHaveBeenCalledWith(
      'p1',
      expect.objectContaining({ target_column: 'compro', dataset_id: 'v9' }),
    );
    const open = await screen.findByRole('link', { name: 'See who to send it to' });
    expect(open).toHaveAttribute('href', '/runs/run1/trials/t1?tab=uplift&treatment=recibio_oferta');
  });

  it('discount on example data: reuses the campaign added before', async () => {
    const user = userEvent.setup();
    m.templates.mockResolvedValue([LEADS]);
    m.sources.mockResolvedValue([
      { id: 'ds7', name: 'Campaña de ejemplo', kind: 'csv_upload', config: { source: 'sample', sample_name: 'caso_campana' } },
    ]);
    renderAt('/workspaces/w1/start?q=discount');
    await screen.findByRole('option', { name: 'Campaña de ejemplo' });
    await user.click(screen.getByRole('button', { name: 'Try it with example data' }));
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'Or use a table already in this workspace' })).toHaveValue('ds7'),
    );
    expect(m.register).not.toHaveBeenCalled();
  });

  it('recommendations: says it takes about a minute while they are built, then opens them', async () => {
    const user = userEvent.setup();
    m.dsList.mockResolvedValue([
      { id: 'v1', version: 1, status: 'active', schema_json: { columns: [{ name: 'customer' }, { name: 'product' }] } },
    ]);
    let finish: (v: unknown) => void = () => {};
    m.recCreate.mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    renderAt('/workspaces/w1/start?q=recommend');
    await screen.findByRole('option', { name: 'invoices.csv' });
    await user.selectOptions(screen.getByRole('combobox', { name: 'Or use a table already in this workspace' }), 'ds1');
    const go = await screen.findByRole('button', { name: 'Build the recommendations' });
    await waitFor(() => expect(go).toBeEnabled());
    await user.click(go);
    expect(await screen.findByText('Building your recommendations…')).toBeInTheDocument();
    expect(screen.getByText(/This takes about a minute/)).toBeInTheDocument();
    expect(m.recCreate).toHaveBeenCalledWith(
      'w1',
      expect.objectContaining({ data_source_id: 'ds1', user_column: 'customer', item_column: 'product' }),
    );
    finish({ id: 'r1' });
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces/w1/deployments?tab=recommender');
  });

  it('read-only members can look but not add data or train', async () => {
    m.access.canWrite = false;
    m.access.isAdmin = false;
    renderAt('/workspaces/w1/start?q=invoices');
    expect(await screen.findByText(/your role in this workspace cannot add data or train/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload a file' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Try it with example data' })).toBeDisabled();
    expect(m.agency).not.toHaveBeenCalled();
  });

  it('every text is translated', async () => {
    renderPseudo(wrap('/workspaces/w1/start', <StartFlow />));
    await screen.findAllByRole('button');
    expectNoRawLiterals(document.body);
  });
});
