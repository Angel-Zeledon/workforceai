/**
 * No-raw-literal coverage for the workspaces namespace: workspace list,
 * workspace detail and home, project detail (with its members tab), use-case
 * templates, notebooks and analyses. Data screens (`data` namespace) have
 * their own tests; their components are mocked out here.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import { Workspaces } from '@/pages/Workspaces';
import { WorkspaceDetail } from '@/pages/WorkspaceDetail';
import { ProjectDetail } from '@/pages/ProjectDetail';
import { UseCaseTemplates } from '@/pages/UseCaseTemplates';
import { Notebooks } from '@/pages/Notebooks';
import { Analyses } from '@/pages/Analyses';
import { GetStartedChecklist } from '@/components/GetStartedChecklist';
import { setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const api = vi.hoisted(() => ({
  workspacesList: vi.fn(),
  workspaceGet: vi.fn(),
  projectsList: vi.fn(),
  projectGet: vi.fn(),
  dataSourcesList: vi.fn(),
  pipelinesList: vi.fn(),
  specsList: vi.fn(),
  deploymentsList: vi.fn(),
  experimentsList: vi.fn(),
  runsForExperiment: vi.fn(),
  onboarding: vi.fn(),
  templates: vi.fn(),
  notebooks: vi.fn(),
  startSession: vi.fn(),
  analyses: vi.fn(),
  analysisGet: vi.fn(),
  analysisResults: vi.fn(),
  membersAccess: vi.fn(),
  membersList: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { list: api.workspacesList, get: api.workspaceGet, create: vi.fn() },
  projectsApi: { list: api.projectsList, get: api.projectGet, create: vi.fn() },
  dataSourcesApi: { list: api.dataSourcesList },
  pipelinesApi: { list: api.pipelinesList },
  pipelineSpecsApi: { listForProject: api.specsList },
  deploymentsApi: { list: api.deploymentsList },
  experimentsApi: { list: api.experimentsList },
  runsApi: { listForExperiment: api.runsForExperiment },
  onboardingApi: { get: api.onboarding },
  sampleDatasetsApi: { quickstart: vi.fn() },
  useCaseTemplatesApi: {
    list: api.templates,
    use: vi.fn(),
    usage: vi.fn().mockResolvedValue({}),
    downloadTemplate: vi.fn(),
  },
  authApi: { config: () => Promise.resolve({ notebook_backend: 'docker' }) },
  notebooksApi: { forProject: api.notebooks, create: vi.fn(), startSession: api.startSession },
  analysesApi: {
    forProject: api.analyses,
    get: api.analysisGet,
    results: api.analysisResults,
    run: vi.fn(),
    runOnce: vi.fn(),
    create: vi.fn(),
  },
  projectMembersApi: {
    access: api.membersAccess,
    list: api.membersList,
    grant: vi.fn(),
    change: vi.fn(),
    remove: vi.fn(),
  },
}));
// Owned by other groups / the data namespace: covered by their own tests.
vi.mock('@/components/DataSourcesSection', () => ({ DataSourcesSection: () => null }));
vi.mock('@/components/SampleDatasetsBrowserModal', () => ({ SampleDatasetsBrowserModal: () => null }));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: () => null }));

const WS = { id: 'w1', name: 'Acme ML', description: 'Team space', created_at: '2026-01-02T10:00:00Z' };
const PROJECT = {
  id: 'p1',
  workspace_id: 'w1',
  name: 'Churn',
  description: 'Who leaves',
  tags: ['tabular', 'q4', 'retention', 'extra'],
  created_at: '2026-01-02T10:00:00Z',
  my_role: 'editor',
};
const stats = (over: Record<string, unknown>) => ({
  total: 0,
  succeeded: 0,
  failed: 0,
  cancelled: 0,
  running: 0,
  queued: 0,
  last_status: null,
  ...over,
});
const EXPERIMENTS = [
  { id: 'e1', name: 'exp-one', task: 'classification', target: 'left', created_at: '2026-01-02T10:00:00Z', run_stats: stats({ total: 3, succeeded: 2, failed: 1, last_status: 'failed' }) },
  { id: 'e2', name: 'exp-two', task: 'regression', target: null, created_at: '2026-01-02T10:00:00Z', run_stats: stats({ total: 1, running: 1 }) },
  { id: 'e3', name: 'exp-three', task: 'clustering', target: null, created_at: '2026-01-02T10:00:00Z', run_stats: stats({ total: 1, cancelled: 1, last_status: 'cancelled' }) },
  { id: 'e4', name: 'exp-four', task: 'anomaly', target: null, created_at: '2026-01-02T10:00:00Z', run_stats: stats({}) },
];
const ONBOARDING = {
  datasets: 1,
  pipelines: 0,
  runs: 0,
  succeeded_run_id: null,
  first_project_id: null,
  first_pipeline_spec_id: null,
};
const RESULT = {
  test_statistic: 2.5,
  p_value: 0.0001,
  effect_size: 0.4,
  effect_size_name: null,
  ci_low: 0.1,
  ci_high: 0.9,
  table: [{ group: 'a', mean: 1.5 }],
  interpretation: 'Server-written interpretation.',
  figure: null,
  extra: {},
};

function at(path: string, route: string, element: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return [
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={element} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ] as const;
}

/** Dates and numbers come out of Intl; they carry no letters except month names. */
const DATE = /[A-Z][a-z]{2} \d{1,2}, \d{4}(, \d{1,2}:\d{2}\s[AP]M)?/;
/** The project description runs straight into its first tag (two data nodes, no separator). */
const WHO_LEAVES = 'Who leavestabular';

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  api.workspacesList.mockResolvedValue([WS, { ...WS, id: 'w2', name: 'Empty desc', description: null }]);
  api.workspaceGet.mockResolvedValue(WS);
  api.projectsList.mockResolvedValue([PROJECT, { ...PROJECT, id: 'p2', name: 'Bare', description: null, tags: [] }]);
  api.projectGet.mockResolvedValue(PROJECT);
  api.dataSourcesList.mockResolvedValue([{ id: 'd1', name: 'iris.csv', kind: 'csv_upload' }]);
  api.pipelinesList.mockResolvedValue([]);
  api.specsList.mockResolvedValue([]);
  api.deploymentsList.mockResolvedValue([]);
  api.experimentsList.mockResolvedValue(EXPERIMENTS);
  api.runsForExperiment.mockResolvedValue([
    { id: 'run-aaa', status: 'succeeded', duration_ms: 1234, created_at: '2026-01-02T10:00:00Z' },
    { id: 'run-bbb', status: 'failed', duration_ms: null, created_at: '2026-01-01T10:00:00Z' },
  ]);
  api.onboarding.mockResolvedValue(ONBOARDING);
  api.membersAccess.mockResolvedValue({ project_id: 'p1', workspace_id: 'w1', role: 'owner', can_edit: true, can_manage: true, default_role: 'editor' });
  api.membersList.mockResolvedValue({
    default_role: 'editor',
    items: [
      { user_id: 'u1', email: 'ann@example.com', display_name: 'Ann Lee', handle: 'ann', workspace_role: 'admin', explicit_role: null, role: 'owner', source: 'workspace_admin', is_active: true, default_role: 'editor', workspace_read_only: false },
      { user_id: 'u2', email: 'bob@example.com', display_name: null, handle: 'bob', workspace_role: 'data_scientist', explicit_role: 'viewer', role: 'viewer', source: 'explicit', is_active: false, default_role: 'editor', workspace_read_only: false },
    ],
  });
});

describe('no raw literals', () => {
  it('workspaces list, then the create dialog', async () => {
    renderPseudo(...at('/', '/', <Workspaces />));
    await screen.findByText('Acme ML');
    expect(screen.getByText(pseudo('No description'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Team space', 'Empty desc'] });
    await userEvent.click(screen.getByRole('button', { name: pseudo('New workspace') }));
    expect(await screen.findByText(pseudo('Create workspace'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Team space', 'Empty desc'] });
  });

  it('workspaces empty state', async () => {
    api.workspacesList.mockResolvedValue([]);
    renderPseudo(...at('/', '/', <Workspaces />));
    await screen.findByText(pseudo('No workspaces yet'));
    expectNoRawLiterals();
  });

  it('workspace detail with projects, then the new-project dialog', async () => {
    renderPseudo(...at('/workspaces/w1', '/workspaces/:id', <WorkspaceDetail />));
    await screen.findByText('Churn');
    const allow = ['Acme ML', 'Team space', 'Churn', 'Who leaves', 'Bare', 'tabular', 'q4', 'retention', DATE];
    expectNoRawLiterals(document.body, { allow });
    await userEvent.click(screen.getByRole('button', { name: pseudo('New project') }));
    expect(await screen.findByText(pseudo('Create project'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow });
  });

  it('workspace detail without projects', async () => {
    api.projectsList.mockResolvedValue([]);
    renderPseudo(...at('/workspaces/w1', '/workspaces/:id', <WorkspaceDetail />));
    await screen.findByText(pseudo('No projects yet'));
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Team space'] });
  });

  it('?new=project opens the new-project dialog once and drops the param', async () => {
    renderPseudo(...at('/workspaces/w1?new=project', '/workspaces/:id', <WorkspaceDetail />));
    expect(await screen.findByText(pseudo('Create project'))).toBeInTheDocument();
    await screen.findByText('Churn');
  });

  it('the old /home URL renders the merged projects page with next steps and the checklist', async () => {
    renderPseudo(...at('/workspaces/w1/home', '/workspaces/:wsId/home', <WorkspaceDetail />));
    await screen.findByText('Churn');
    await screen.findByText(pseudo('1 of 4 complete'));
    // Mocked experiments include a running run -> in progress (both cards share them).
    expect((await screen.findAllByText(pseudo('Training in progress'))).length).toBe(2);
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Team space', 'Churn', 'Who leaves', 'Bare', 'tabular', 'q4', 'retention', DATE] });
  });

  it('project card next step follows real run stats', async () => {
    api.experimentsList.mockResolvedValue([]);
    renderPseudo(...at('/workspaces/w1', '/workspaces/:id', <WorkspaceDetail />));
    expect((await screen.findAllByText(pseudo('Next: add data and build a pipeline'))).length).toBe(2);
  });

  it('get-started checklist error state', async () => {
    api.onboarding.mockRejectedValue(new Error('api down'));
    renderPseudo(...at('/w', '/w', <GetStartedChecklist wsId="w1" />));
    await screen.findByRole('alert');
    expectNoRawLiterals(document.body, { allow: [/api down/] });
  });

  it('project overview: stepper, recent runs and pipelines', async () => {
    api.specsList.mockResolvedValue([
      { id: 's1', name: 'Pipe A', version: 2, steps: [{}, {}], created_at: '2026-01-02T10:00:00Z' },
    ]);
    renderPseudo(...at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />));
    await screen.findByText('Pipe A');
    expect(screen.getByText(pseudo('Recent runs'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['Acme ML', 'Churn', WHO_LEAVES, 'Who leaves', 'run-aa', 'run-bb', 'tabular', 'q4', 'retention', 'extra', 'Pipe A', 'exp-one', 'exp-two', 'exp-three', 'exp-four', 'left', DATE, /v\d+/],
    });
  });

  it('project overview with no data: add data is the next step', async () => {
    api.dataSourcesList.mockResolvedValue([]);
    api.experimentsList.mockResolvedValue([]);
    renderPseudo(...at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />));
    await screen.findByText(pseudo('No runs yet'));
    expect(screen.getByRole('link', { name: pseudo('Add data') })).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Churn', WHO_LEAVES, 'Who leaves', 'tabular', 'q4', 'retention', 'extra'] });
  });

  it('project overview read-only has no create action; members open in a dialog', async () => {
    api.projectGet.mockResolvedValue({ ...PROJECT, tags: [], my_role: 'viewer' });
    api.experimentsList.mockResolvedValue([]);
    renderPseudo(...at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />));
    await screen.findByText(pseudo('No runs yet'));
    expect(screen.getByText(pseudo('Read-only'))).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: pseudo('New pipeline') })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: pseudo('More actions') }));
    await userEvent.click(screen.getByRole('menuitem', { name: pseudo('Members and access') }));
    const dialog = await screen.findByRole('dialog');
    const row = await within(dialog).findByTestId('member-u2');
    expect(within(row).getByText(pseudo('inactive'))).toBeInTheDocument();
  });

  it('project members for a non-owner on a private instance', async () => {
    api.membersAccess.mockResolvedValue({ project_id: 'p1', workspace_id: 'w1', role: 'editor', can_edit: true, can_manage: false, default_role: 'none' });
    api.membersList.mockResolvedValue({
      default_role: 'none',
      items: [
        { user_id: 'u3', email: 'cy@example.com', display_name: 'Cy', handle: 'cy', workspace_role: 'member', explicit_role: null, role: null, source: 'default', is_active: true, default_role: null, workspace_read_only: false },
      ],
    });
    api.experimentsList.mockResolvedValue([]);
    renderPseudo(...at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />));
    await userEvent.click(await screen.findByRole('button', { name: pseudo('More actions') }));
    await userEvent.click(screen.getByRole('menuitem', { name: pseudo('Members and access') }));
    await screen.findByTestId('member-u3');
    expect(screen.getByText(pseudo('No access'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Churn', WHO_LEAVES, 'Who leaves', 'tabular', 'q4', 'retention', 'extra', 'Cy', /cy@example\.com·?/, '@cy'] });
  });

  it('use-case templates', async () => {
    api.templates.mockResolvedValue([
      {
        id: 'churn-prediction',
        version: 2,
        title: 'Customer churn',
        description: 'Find who leaves.',
        task: 'classification',
        sample_dataset: 'caso_abandono',
        target: 'abandono',
        algorithms: ['lr', 'rf'],
        preprocessing: [],
        icon: 'user-minus',
        minutes: 3,
        problem: 'Customers cancel.',
        who: 'Retention teams.',
        metric_why: 'AUC ranks.',
        models_why: 'Simple baseline.',
        own_data: 'One row per customer.',
        result_use: 'Call the customers at the top of the list.',
        expected: { metric: 'AUC', low: 0.65, high: 0.8 },
        columns: [
          { name: 'plan', role: 'feature', kind: 'categorical', meaning: 'Plan tier.' },
          { name: 'abandono', role: 'target', kind: 'binary', meaning: 'Cancelled.' },
        ],
        steps: [{ id: 's', type: 'one_hot_encoding', columns: ['plan'], why: 'Makes 0/1.' }],
        forecast: null,
      },
    ]);
    renderPseudo(...at('/workspaces/w1/use-cases', '/workspaces/:wsId/use-cases', <UseCaseTemplates />));
    await screen.findByText('Customer churn');
    const allow = [
      'Acme ML', 'Customer churn', 'Find who leaves.', 'Retention teams.', 'Customers cancel.',
      'AUC ranks.', 'Simple baseline.', 'One row per customer.', 'Plan tier.', 'Cancelled.',
      'Makes 0/1.', 'plan', 'abandono', 'caso_abandono', 'plan, abandono', 'AUC', /^lr, rf$/,
      'Call the customers at the top of the list.',
    ];
    expectNoRawLiterals(document.body, { allow });
    await userEvent.click(screen.getAllByRole('button', { name: /Customer churn/ })[0]);
    await screen.findByRole('article');
    expectNoRawLiterals(document.body, { allow });
  });

  it('use-case templates empty state', async () => {
    api.templates.mockResolvedValue([]);
    renderPseudo(...at('/workspaces/w1/use-cases', '/workspaces/:wsId/use-cases', <UseCaseTemplates />));
    await screen.findByText(pseudo('No use cases available'));
    expectNoRawLiterals(document.body, { allow: ['Acme ML'] });
  });

  it('notebooks list, create dialog and both session dialogs', async () => {
    api.notebooks.mockResolvedValue([
      { id: 'n1', name: 'eda.ipynb', kernel: 'python3', last_modified_at: '2026-01-02T10:00:00Z' },
    ]);
    const KERNELS = ['python3', 'R (ir)', 'Julia 1.9'];
    renderPseudo(...at('/workspaces/w1/projects/p1/notebooks', '/workspaces/:wsId/projects/:projectId/notebooks', <Notebooks />));
    await screen.findByText('eda.ipynb');
    // v2 header: the trail comes from the route registry (no Back button).
    const crumbs = await screen.findByRole('navigation', { name: pseudo('Breadcrumb') });
    expect(await within(crumbs).findByRole('link', { name: PROJECT.name })).toHaveAttribute('href', '/workspaces/w1/projects/p1');
    expectNoRawLiterals(document.body, { allow: ['eda.ipynb', ...KERNELS, DATE, WS.name, PROJECT.name] });

    await userEvent.click(screen.getByRole('button', { name: pseudo('New notebook') }));
    expect(await screen.findByText(pseudo('Kernel'), { selector: 'span' })).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['eda.ipynb', ...KERNELS, DATE, WS.name, PROJECT.name] });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Cancel') }));

    api.startSession.mockResolvedValue({ id: 'abcdef123456', url: 'pycaret://local-notebook', token: 't' });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Open') }));
    await screen.findByText(pseudo('Notebook backend unavailable.'));
    expectNoRawLiterals(document.body, { allow: ['eda.ipynb', ...KERNELS, DATE, WS.name, PROJECT.name] });
  });

  it('notebooks empty state and the embedded session', async () => {
    api.notebooks.mockResolvedValue([]);
    const { unmount } = renderPseudo(...at('/workspaces/w1/projects/p1/notebooks', '/workspaces/:wsId/projects/:projectId/notebooks', <Notebooks />));
    await screen.findByText(pseudo('No notebooks yet'));
    expectNoRawLiterals(document.body, { allow: [WS.name, PROJECT.name] });
    unmount();

    api.notebooks.mockResolvedValue([{ id: 'n1', name: 'eda.ipynb', kernel: 'python3', last_modified_at: null }]);
    api.startSession.mockResolvedValue({ id: 'abcdef123456', url: 'http://jupyter.local/lab', token: 't' });
    renderPseudo(...at('/workspaces/w1/projects/p1/notebooks', '/workspaces/:wsId/projects/:projectId/notebooks', <Notebooks />));
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Open') }));
    expect(await within(await screen.findByRole('dialog')).findByRole('link')).toHaveAttribute(
      'href',
      'http://jupyter.local/lab',
    );
    expectNoRawLiterals(document.body, { allow: ['eda.ipynb', 'python3', 'R (ir)', 'Julia 1.9', WS.name, PROJECT.name] });
  });

  it('analyses list, wizard and result pane', async () => {
    api.analyses.mockResolvedValue([
      { id: 'a1', name: 'height-test', kind: 'ttest', created_at: '2026-01-02T10:00:00Z' },
    ]);
    api.analysisGet.mockResolvedValue({ id: 'a1', name: 'height-test', kind: 'ttest' });
    api.analysisResults.mockResolvedValue([
      { run_id: 'r1', status: 'succeeded', started_at: '2026-01-02T10:00:00Z', duration_ms: 42, metrics: RESULT, params: {} },
    ]);
    renderPseudo(...at('/workspaces/w1/projects/p1/analyses', '/workspaces/:wsId/projects/:projectId/analyses', <Analyses />));
    await screen.findByText('height-test');
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Churn', 'height-test', DATE] });

    // Wizard (the procedure picker lists every kind).
    await userEvent.click(screen.getByRole('button', { name: pseudo('Paired t-test') }));
    await screen.findByText('iris.csv');
    expect(screen.getByText(pseudo('Column A'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Churn', 'iris.csv'] });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Cancel') }));

    // Result pane with a saved run, opened from the keyboard-reachable name button.
    const openButton = await screen.findByRole('button', { name: 'height-test' });
    openButton.focus();
    await userEvent.keyboard('{Enter}');
    await screen.findByText('Server-written interpretation.');
    expect(screen.getByText(pseudo('History (1)'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Churn', 'height-test', /height-test ·/, 'Server-written interpretation.', DATE, /[\d.,]+E-?\d+/] });
  });

  it('analyses empty list and a result pane without runs', async () => {
    api.analyses.mockResolvedValue([]);
    renderPseudo(...at('/workspaces/w1/projects/p1/analyses', '/workspaces/:wsId/projects/:projectId/analyses', <Analyses />));
    await screen.findByText(pseudo('Nothing saved yet — pick a procedure above to start.'));
    expectNoRawLiterals(document.body, { allow: ['Acme ML', 'Churn'] });
  });
});

describe('Spanish', () => {
  it('the workspace list renders in Spanish', async () => {
    await act(() => setLanguage('es'));
    render(...at('/', '/', <Workspaces />));
    expect(await screen.findByRole('heading', { name: 'Espacios de trabajo' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Nuevo espacio de trabajo' })).toBeInTheDocument();
    await act(() => setLanguage('en'));
  });
});
