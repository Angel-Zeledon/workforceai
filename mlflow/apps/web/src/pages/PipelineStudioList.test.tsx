import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PipelineStudioList } from './PipelineStudioList';

const getWsMock = vi.fn();
const getProjectMock = vi.fn();
const listSpecsMock = vi.fn();
const listExperimentsMock = vi.fn();
const listDataSourcesMock = vi.fn();
const profileMock = vi.fn();
const createSpecMock = vi.fn();
const listDatasetsMock = vi.fn();
const refreshDatasetMock = vi.fn();
const cloneMock = vi.fn();
const removeMock = vi.fn();
const saveTemplateMock = vi.fn();
const listTemplatesMock = vi.fn();
const createFromTemplateMock = vi.fn();
const removeTemplateMock = vi.fn();
const listRunsMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  autofeApi: {},
  workspacesApi: { get: (id: string) => getWsMock(id) },
  projectsApi: { get: (ws: string, id: string) => getProjectMock(ws, id) },
  pipelineSpecsApi: {
    listForProject: (id: string) => listSpecsMock(id),
    create: (id: string, body: unknown) => createSpecMock(id, body),
    clone: (id: string, body: unknown) => cloneMock(id, body),
    remove: (id: string) => removeMock(id),
    saveAsTemplate: (id: string, body: unknown) => saveTemplateMock(id, body),
  },
  pipelineTemplatesApi: {
    list: (ws: string) => listTemplatesMock(ws),
    remove: (id: string) => removeTemplateMock(id),
    createPipeline: (id: string, body: unknown) => createFromTemplateMock(id, body),
  },
  experimentsApi: { list: (id: string) => listExperimentsMock(id) },
  runsApi: { listForProject: (id: string, p: unknown) => listRunsMock(id, p) },
  dataSourcesApi: {
    list: (ws: string) => listDataSourcesMock(ws),
    profile: (id: string, n: number) => profileMock(id, n),
  },
  datasetsApi: {
    list: (id: string) => listDatasetsMock(id),
    refresh: (id: string) => refreshDatasetMock(id),
  },
}));

const navigateMock = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return { ...actual, useNavigate: () => navigateMock };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/projects/proj-1/pipeline-studio']}>
        <Routes>
          <Route
            path="/workspaces/:wsId/projects/:projectId/pipeline-studio"
            element={<PipelineStudioList />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getWsMock.mockResolvedValue({
    id: 'ws-1',
    name: 'Demo',
    description: null,
    created_at: '',
    created_by: 'u',
  });
  getProjectMock.mockResolvedValue({
    id: 'proj-1',
    workspace_id: 'ws-1',
    name: 'Project 1',
    description: null,
    tags: [],
    created_at: '',
    created_by: 'u',
  });
  listExperimentsMock.mockResolvedValue([]);
  listDataSourcesMock.mockResolvedValue([]);
  listTemplatesMock.mockResolvedValue([]);
  listRunsMock.mockResolvedValue({ items: [], total: 0, limit: 100, offset: 0 });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('<PipelineStudioList>', () => {
  it('shows an empty state when there are no pipelines yet', async () => {
    listSpecsMock.mockResolvedValue([]);
    render(wrap());
    expect(await screen.findByText(/no pipelines yet/i)).toBeInTheDocument();
  });

  it('says where each pipeline stands: never trained, training, or its latest result', async () => {
    listSpecsMock.mockResolvedValue([
      { id: 's1', name: 'Never', experiment_id: 'e1', version: 1, steps: [], created_at: '2026-11-01T00:00:00Z' },
      { id: 's2', name: 'Busy', experiment_id: 'e2', version: 2, steps: [], created_at: '2026-11-01T00:00:00Z' },
      { id: 's3', name: 'Done', experiment_id: 'e3', version: 3, steps: [], created_at: '2026-11-01T00:00:00Z' },
    ]);
    const run = (id: string, exp: string, status: string, at: string) => ({
      id,
      experiment_id: exp,
      status,
      created_at: at,
      best_model_id: 'rf',
      best_model_name: 'Random Forest',
      primary_metric: null,
      primary_metric_value: null,
    });
    listRunsMock.mockResolvedValue({
      items: [
        run('r1', 'e2', 'running', '2026-11-02T00:00:00Z'),
        run('r2', 'e3', 'succeeded', '2026-11-02T00:00:00Z'),
        run('r3', 'e3', 'succeeded', '2026-11-03T00:00:00Z'),
      ],
      total: 3,
      limit: 100,
      offset: 0,
    });
    render(wrap());
    await screen.findByText('Never');
    await waitFor(() => {
      const states = screen.getAllByTestId('pipeline-run-state').map((n) => n.textContent);
      expect(states[0]).toBe('Not trained yet');
      expect(states[1]).toBe('Training…');
      expect(states[2]).toMatch(/^Latest of 2 runs/);
    });
    // A pipeline opens where its work stands: results once trained, the train step otherwise.
    const links = screen.getAllByRole('link');
    expect(links.find((l) => l.textContent?.includes('Done'))).toHaveAttribute('href', expect.stringContaining('?step=results'));
    expect(links.find((l) => l.textContent?.includes('Never'))).toHaveAttribute('href', expect.stringContaining('?step=train'));
  });

  it('offers the quick train wizard under the New menu', async () => {
    listSpecsMock.mockResolvedValue([]);
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: /^new$/i }));
    expect(screen.getByRole('menuitem', { name: /quick train wizard/i })).toHaveAttribute(
      'href',
      expect.stringMatching(/\/experiments\/new$/),
    );
  });

  it('lists existing pipeline specs with their task pill and version', async () => {
    listSpecsMock.mockResolvedValue([
      {
        id: 'spec-1',
        experiment_id: 'exp-1',
        dataset_id: 'ds-1',
        data_source_id: 'src-1',
        name: 'Churn recipe',
        family_id: 'fam-1',
        version: 2,
        steps: [{ id: 's1', type: 'standard_scaler', columns: [], params: {}, enabled: true }],
        model_selection: { mode: 'single' },
        created_at: new Date().toISOString(),
        created_by: 'u',
      },
    ]);
    listExperimentsMock.mockResolvedValue([
      {
        id: 'exp-1',
        project_id: 'proj-1',
        name: 'pipeline-studio:Churn recipe',
        task: 'classification',
        target: 'churn',
        setup_params: {},
        data_source_id: null,
        created_at: '',
        created_by: 'u',
        run_stats: {
          total: 0,
          succeeded: 0,
          failed: 0,
          cancelled: 0,
          running: 0,
          queued: 0,
          last_status: null,
          last_finished_at: null,
        },
      },
    ]);

    render(wrap());
    expect(await screen.findByText('Churn recipe')).toBeInTheDocument();
    expect(screen.getByText('classification')).toBeInTheDocument();
    expect(screen.getByText('v2')).toBeInTheDocument();
    expect(screen.getByText('1 step')).toBeInTheDocument();
  });

  it('creates a pipeline: snapshots the dataset if needed, creates the spec, and navigates', async () => {
    listSpecsMock.mockResolvedValue([]);
    listDataSourcesMock.mockResolvedValue([
      {
        id: 'src-1',
        workspace_id: 'ws-1',
        name: 'iris.csv',
        kind: 'csv_upload',
        description: null,
        config: {},
        created_at: '',
        created_by: 'u',
      },
    ]);
    listDatasetsMock.mockResolvedValue([]);
    refreshDatasetMock.mockResolvedValue({ id: 'dataset-1' });
    // After refresh, list() is called again in the mutation.
    listDatasetsMock.mockResolvedValueOnce([]).mockResolvedValueOnce([{ id: 'dataset-1' }]);
    profileMock.mockResolvedValue({
      name: 'iris.csv',
      shape: { rows: 10, cols: 2 },
      memory_bytes: 0,
      duplicates: 0,
      missing_total: 0,
      missing_pct: 0,
      type_counts: {},
      columns: [
        {
          name: 'species',
          dtype: 'object',
          kind: 'categorical',
          missing: 0,
          missing_pct: 0,
          unique: 3,
          cardinality_pct: 0.3,
          is_constant: false,
          is_id_like: false,
          stats: null,
          histogram: [],
          top_values: [],
          sample_values: [],
        },
      ],
      correlations: null,
      warnings: [],
      sample: [],
    });
    createSpecMock.mockResolvedValue({
      id: 'spec-new',
      experiment_id: 'exp-new',
      dataset_id: 'dataset-1',
      data_source_id: 'src-1',
      name: 'My pipeline',
      family_id: 'fam-new',
      version: 1,
      steps: [],
      model_selection: { mode: 'single' },
      created_at: new Date().toISOString(),
      created_by: 'u',
    });

    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByRole('button', { name: /^new$/i }));
    await user.click(screen.getByRole('menuitem', { name: /new pipeline/i }));
    await user.type(screen.getByLabelText(/^name$/i), 'My pipeline');
    await waitFor(() =>
      expect(screen.getByRole('option', { name: 'iris.csv' })).toBeInTheDocument(),
    );
    await user.selectOptions(screen.getByLabelText(/^dataset$/i), 'src-1');
    await waitFor(() =>
      expect(screen.getByRole('option', { name: 'species' })).toBeInTheDocument(),
    );
    await user.selectOptions(screen.getByLabelText(/^target column/i), 'species');
    await user.click(screen.getByRole('button', { name: /create pipeline/i }));

    await waitFor(() => expect(createSpecMock).toHaveBeenCalled());
    expect(createSpecMock).toHaveBeenCalledWith('proj-1', {
      name: 'My pipeline',
      task: 'classification',
      target_column: 'species',
      dataset_id: 'dataset-1',
      steps: [],
      model_selection: { mode: 'single' },
    });
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith(
        '/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-new?step=columns&welcome=new',
      ),
    );
  });

  it('offers time series forecasting, which asks for the series to forecast', async () => {
    listSpecsMock.mockResolvedValue([]);
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: /^new$/i }));
    await user.click(screen.getByRole('menuitem', { name: /new pipeline/i }));
    const task = screen.getByLabelText(/^task$/i);
    expect(
      within(task).getByRole('option', { name: 'Time series forecasting' }),
    ).toBeInTheDocument();
    await user.selectOptions(task, 'time_series');
    expect(task).toHaveValue('time_series');
  });

  const SPEC = {
    id: 'spec-1',
    experiment_id: 'exp-1',
    dataset_id: 'ds-1',
    data_source_id: 'src-1',
    name: 'Churn recipe',
    family_id: 'fam-1',
    version: 1,
    steps: [],
    model_selection: { mode: 'single' },
    created_at: new Date().toISOString(),
    created_by: 'u',
  };
  const TEMPLATE = {
    id: 't1',
    workspace_id: 'ws-1',
    name: 'Baseline recipe',
    description: null,
    task: 'classification',
    steps: [],
    model_selection: { mode: 'single' },
    created_at: '',
    created_by: 'u',
  };
  const CSV = {
    id: 'src-2',
    workspace_id: 'ws-1',
    name: 'second.csv',
    kind: 'csv_upload',
    description: null,
    created_at: '',
    created_by: 'u',
  };

  it('duplicates a pipeline', async () => {
    listSpecsMock.mockResolvedValue([SPEC]);
    cloneMock.mockResolvedValue({ ...SPEC, id: 'spec-2' });
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /duplicate churn recipe/i }));
    await userEvent.click(screen.getByRole('button', { name: /^duplicate$/i }));
    await waitFor(() =>
      expect(cloneMock).toHaveBeenCalledWith('spec-1', { name: null, dataset_id: null }),
    );
  });

  it('duplicates onto another dataset with a target override', async () => {
    listSpecsMock.mockResolvedValue([SPEC]);
    listDataSourcesMock.mockResolvedValue([CSV]);
    listDatasetsMock.mockResolvedValue([{ id: 'ds-9' }]);
    cloneMock.mockResolvedValue({ ...SPEC, id: 'spec-2' });
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /duplicate churn recipe/i }));
    await screen.findByRole('option', { name: 'second.csv' });
    await userEvent.selectOptions(screen.getByLabelText('Dataset'), 'src-2');
    await userEvent.type(screen.getByLabelText(/^target column/i), 'y');
    await userEvent.click(screen.getByRole('button', { name: /^duplicate$/i }));
    await waitFor(() =>
      expect(cloneMock).toHaveBeenCalledWith('spec-1', {
        name: null,
        dataset_id: 'ds-9',
        target_column: 'y',
      }),
    );
  });

  it('shows the API error and resets the dialog when reopened', async () => {
    listSpecsMock.mockResolvedValue([SPEC]);
    cloneMock.mockRejectedValue(new Error('column ghost missing'));
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /duplicate churn recipe/i }));
    await userEvent.type(screen.getByLabelText('Name'), 'Typed name');
    await userEvent.click(screen.getByRole('button', { name: /^duplicate$/i }));
    expect(await screen.findByText(/column ghost missing/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /cancel/i }));
    await userEvent.click(screen.getByRole('button', { name: /duplicate churn recipe/i }));
    expect(screen.getByLabelText('Name')).toHaveValue('');
    expect(screen.queryByText(/column ghost missing/i)).not.toBeInTheDocument();
  });

  it('deletes a pipeline after confirmation and the row disappears', async () => {
    listSpecsMock.mockResolvedValueOnce([SPEC]).mockResolvedValue([]);
    removeMock.mockResolvedValue(undefined);
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /delete churn recipe/i }));
    await userEvent.click(screen.getByRole('button', { name: /^delete$/i }));
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('spec-1'));
    await waitFor(() => expect(screen.queryByText('Churn recipe')).not.toBeInTheDocument());
  });

  it('saves a template and shows the gallery hint when there are none', async () => {
    listSpecsMock.mockResolvedValue([SPEC]);
    saveTemplateMock.mockResolvedValue({});
    render(wrap());
    expect(await screen.findByText(/save as template" on a pipeline/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /save churn recipe as template/i }));
    await userEvent.click(screen.getByRole('button', { name: /save template/i }));
    await waitFor(() => expect(saveTemplateMock).toHaveBeenCalledWith('spec-1', { name: null }));
  });

  it('creates a pipeline from a template and navigates', async () => {
    listSpecsMock.mockResolvedValue([]);
    listTemplatesMock.mockResolvedValue([TEMPLATE]);
    createFromTemplateMock.mockResolvedValue({ ...SPEC, id: 'spec-7' });
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /use template/i }));
    expect(screen.getByLabelText('Name')).toHaveValue('Baseline recipe');
    await userEvent.click(screen.getByRole('button', { name: /create pipeline/i }));
    await waitFor(() =>
      expect(createFromTemplateMock).toHaveBeenCalledWith('t1', {
        project_id: 'proj-1',
        name: 'Baseline recipe',
        dataset_id: null,
        target_column: null,
      }),
    );
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith(
        '/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-7',
      ),
    );
  });

  it('requires a target column when a template is bound to a dataset', async () => {
    listSpecsMock.mockResolvedValue([]);
    listTemplatesMock.mockResolvedValue([TEMPLATE]);
    listDataSourcesMock.mockResolvedValue([CSV]);
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /use template/i }));
    await screen.findByRole('option', { name: 'second.csv' });
    await userEvent.selectOptions(screen.getByLabelText('Dataset'), 'src-2');
    expect(screen.getByRole('button', { name: /create pipeline/i })).toBeDisabled();
  });

  it('deletes a template only after confirmation and shows API errors', async () => {
    listSpecsMock.mockResolvedValue([]);
    listTemplatesMock.mockResolvedValue([TEMPLATE]);
    removeTemplateMock.mockRejectedValueOnce(new Error('template is locked'));
    render(wrap());
    await userEvent.click(
      await screen.findByRole('button', { name: /delete template baseline recipe/i }),
    );
    expect(removeTemplateMock).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /^delete template$/i }));
    expect(await screen.findByText(/template is locked/i)).toBeInTheDocument();
    removeTemplateMock.mockResolvedValueOnce(undefined);
    await userEvent.click(screen.getByRole('button', { name: /^delete template$/i }));
    await waitFor(() => expect(removeTemplateMock).toHaveBeenCalledTimes(2));
  });

  it('the create dialog says what is missing, caps the name and explains the task', async () => {
    listSpecsMock.mockResolvedValue([]);
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: /^new$/i }));
    await user.click(screen.getByRole('menuitem', { name: /^new pipeline$/i }));
    const dialog = await screen.findByRole('dialog');
    // No data source in the workspace: the way out opens "Add data", not a dead end.
    expect(within(dialog).getByRole('button', { name: /^add data$/i })).toBeInTheDocument();
    expect(within(dialog).getByTestId('create-missing')).toHaveTextContent(/give it a name/i);
    expect(within(dialog).getByLabelText(/^name$/i)).toHaveAttribute('maxlength', '100');
    await user.hover(within(dialog).getByRole('button', { name: /about task/i }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/classification picks a category/i);
    await user.type(within(dialog).getByLabelText(/^name$/i), 'Churn');
    expect(within(dialog).getByTestId('create-missing')).toHaveTextContent(/pick a data source/i);
  });
});
