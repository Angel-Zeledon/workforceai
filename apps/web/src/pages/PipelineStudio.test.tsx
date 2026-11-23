import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PipelineStudio } from './PipelineStudio';
import type { PipelineSpecRead } from '@/api/types';

// Several clicks per test; give them room on a busy machine.
vi.setConfig({ testTimeout: 30_000 });

const getSpecMock = vi.fn();
const getExperimentMock = vi.fn();
const updateSpecMock = vi.fn();
const validateSpecMock = vi.fn();
const executeSpecMock = vi.fn();
const versionsMock = vi.fn();
const catalogMock = vi.fn();
const modelsMock = vi.fn();
const metricsMock = vi.fn();
const profileMock = vi.fn();
const recommendationsMock = vi.fn();
const listDismissalsMock = vi.fn();
const dismissMock = vi.fn();
const restoreDismissalsMock = vi.fn();
const listForExperimentMock = vi.fn();
const getRunMock = vi.fn();
const runTrialsMock = vi.fn();
const llmSettingsMock = vi.fn();
const suggestPipelineMock = vi.fn();
const recordDecisionMock = vi.fn();
const previewStepMock = vi.fn();
const accessMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  pipelineSpecsApi: {
    get: (id: string) => getSpecMock(id),
    update: (id: string, body: unknown) => updateSpecMock(id, body),
    validate: (id: string, cols: unknown) => validateSpecMock(id, cols),
    previewStep: (id: string, body: unknown) => previewStepMock(id, body),
    execute: (id: string, body: unknown) => executeSpecMock(id, body),
    versions: (familyId: string) => versionsMock(familyId),
    recommendationDismissals: (id: string) => listDismissalsMock(id),
    dismissRecommendation: (id: string, rule: string) => dismissMock(id, rule),
    restoreRecommendations: (id: string, rule?: string) => restoreDismissalsMock(id, rule),
  },
  experimentsApi: { get: (projectId: string, id: string) => getExperimentMock(projectId, id) },
  pipelineStepsApi: { catalog: () => catalogMock() },
  projectMembersApi: { access: (id: string) => accessMock(id) },
  describeApi: {
    models: (task: string) => modelsMock(task),
    metrics: (task: string) => metricsMock(task),
  },
  dataSourcesApi: {
    profile: (id: string) => profileMock(id),
    recommendations: (id: string, opts?: unknown) => recommendationsMock(id, opts),
  },
  runsApi: {
    listForExperiment: (id: string) => listForExperimentMock(id),
    get: (id: string) => getRunMock(id),
    trials: (id: string) => runTrialsMock(id),
  },
  llmApi: {
    getSettings: (ws: string) => llmSettingsMock(ws),
    suggestPipeline: (body: unknown) => suggestPipelineMock(body),
    recordDecision: (id: string, d: string) => recordDecisionMock(id, d),
  },
}));

const navigateMock = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return { ...actual, useNavigate: () => navigateMock };
});

/** Standardise `age` from its row. */
async function standardiseAge(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: 'Choose a transformation for age' }));
  await user.click(within(screen.getByTestId('operation-picker')).getByRole('button', { name: /^Standardise/ }));
}

const go = (user: ReturnType<typeof userEvent.setup>, stage: 'columns' | 'models' | 'review') =>
  user.click(screen.getByTestId(`stage-${stage}`));

/** Pick the only algorithm and start training from Review & run. */
async function pickAndTrain(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByText('iris.csv');
  await go(user, 'models');
  await user.click(await screen.findByRole('checkbox', { name: 'Logistic Regression' }));
  await user.click(screen.getByRole('button', { name: /Next: Review & run/ }));
  await user.click(screen.getByRole('button', { name: 'Train 1 model' }));
}

/** The URL the page is at, for the tests that move around. */
function Where() {
  const { search } = useLocation();
  return <output data-testid="where">{search}</output>;
}

const PREVIEW_OK = {
  status: 'ok',
  error: null,
  message: null,
  input_columns: ['age'],
  output_columns: ['age'],
  added_columns: [],
  removed_columns: [],
  before: { columns: ['age'], rows: [[30], [40]] },
  after: { columns: ['age'], rows: [[-1], [1]] },
  sample_rows: 150,
};

function wrap(extra?: ReactNode, search = '') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter
        initialEntries={[`/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-1${search}`]}
      >
        {extra}
        <Routes>
          <Route
            path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId"
            element={<PipelineStudio />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const BASE_SPEC: PipelineSpecRead = {
  id: 'spec-1',
  experiment_id: 'exp-1',
  dataset_id: 'ds-1',
  data_source_id: 'src-1',
  name: 'My pipeline',
  family_id: 'fam-1',
  version: 1,
  steps: [],
  model_selection: { mode: 'single' },
  created_at: new Date().toISOString(),
  created_by: 'u',
};

function makeRun(id: string, status: string, error: string | null = null) {
  return {
    id,
    experiment_id: 'exp-1',
    project_id: 'proj-1',
    workspace_id: 'ws-1',
    status,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    error,
    leaderboard: null,
    metrics_summary: null,
    snapshot: { task: 'classification' },
    created_at: new Date().toISOString(),
    created_by: 'u',
  };
}

function makeTrial(
  id: string,
  model_id: string,
  status: string,
  error: string | null = null,
) {
  return {
    id,
    run_id: 'run-1',
    model_id,
    name: null,
    rank: null,
    metrics: {},
    is_best: false,
    status,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    error,
    fitted_pipeline_id: null,
    has_artifact: false,
    size_bytes: null,
    kind: 'compare',
    parent_trial_ids: [],
    created_at: null,
  };
}

const CATALOG = [
  {
    id: 'standard_scaler',
    name: 'Standard scaler',
    category: 'scaling',
    description: 'Z-score scale numeric columns.',
    applicable_dtypes: ['numeric'],
    param_schema: [],
    changes_columns: false,
  },
];

const RUN_STATS = {
  total: 0,
  succeeded: 0,
  failed: 0,
  cancelled: 0,
  running: 0,
  queued: 0,
  last_status: null,
  last_finished_at: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  accessMock.mockResolvedValue({ can_edit: true, can_manage: true });
  getSpecMock.mockResolvedValue(BASE_SPEC);
  getExperimentMock.mockResolvedValue({
    id: 'exp-1',
    project_id: 'proj-1',
    name: 'pipeline-studio:My pipeline',
    task: 'classification',
    target: 'target',
    setup_params: {},
    data_source_id: null,
    created_at: '',
    created_by: 'u',
    run_stats: RUN_STATS,
  });
  recommendationsMock.mockResolvedValue({
    data_source_id: 'src-1',
    target_column: 'target',
    recommendations: [],
  });
  listDismissalsMock.mockResolvedValue({
    spec_family_id: 'fam-1',
    data_source_id: 'src-1',
    rules: [],
  });
  dismissMock.mockImplementation(async (_id: string, rule: string) => ({
    spec_family_id: 'fam-1',
    data_source_id: 'src-1',
    rules: [rule],
  }));
  restoreDismissalsMock.mockResolvedValue({
    spec_family_id: 'fam-1',
    data_source_id: 'src-1',
    rules: [],
  });
  profileMock.mockResolvedValue({
    name: 'iris.csv',
    shape: { rows: 150, cols: 3 },
    memory_bytes: 0,
    duplicates: 0,
    missing_total: 0,
    missing_pct: 0,
    type_counts: {},
    columns: [
      {
        name: 'age',
        dtype: 'int64',
        kind: 'numeric',
        missing: 0,
        missing_pct: 0,
        unique: 40,
        cardinality_pct: 0.4,
        is_constant: false,
        is_id_like: false,
        stats: null,
        histogram: [],
        top_values: [],
        sample_values: [],
      },
      {
        name: 'target',
        dtype: 'int64',
        kind: 'numeric',
        missing: 0,
        missing_pct: 0,
        unique: 2,
        cardinality_pct: 0.02,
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
  catalogMock.mockResolvedValue(CATALOG);
  modelsMock.mockResolvedValue([
    {
      id: 'lr',
      name: 'Logistic Regression',
      task: 'classification',
      description: '',
      library: 'sklearn',
      gpu_enabled: false,
      is_turbo: true,
      is_available: true,
      hyperparameters: [],
      tags: [],
    },
  ]);
  metricsMock.mockResolvedValue([
    {
      id: 'Accuracy',
      name: 'Accuracy',
      task: 'classification',
      greater_is_better: true,
      description: '',
      is_default: true,
      is_available: true,
    },
  ]);
  versionsMock.mockResolvedValue([BASE_SPEC]);
  listForExperimentMock.mockResolvedValue([]);
  getRunMock.mockResolvedValue(makeRun('run-1', 'running'));
  runTrialsMock.mockResolvedValue({ run_id: 'run-1', items: [] });
  llmSettingsMock.mockResolvedValue(null);
  recordDecisionMock.mockResolvedValue({});
  previewStepMock.mockResolvedValue(PREVIEW_OK);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('<PipelineStudio>', () => {
  it('opens on the columns: the data, every column with what happens to it, and the steps in order', async () => {
    render(wrap());
    expect(await screen.findByText('iris.csv')).toBeInTheDocument();
    expect(screen.getByTestId('dataset-strip')).toHaveTextContent('150 rows · 3 cols');
    expect(screen.getByTestId('dataset-strip')).toHaveTextContent('Predicts target');
    expect(screen.getByRole('link', { name: 'Explore the data' })).toHaveAttribute(
      'href',
      '/workspaces/ws-1/datasets/src-1/profile?project=proj-1',
    );
    expect(await screen.findByRole('heading', { name: 'What to do with each column' })).toBeInTheDocument();
    expect(screen.getByText('No changes')).toBeInTheDocument();
    expect(screen.getByTestId('step-list')).toHaveTextContent('No steps yet');
    expect(screen.getByText('All changes saved')).toBeInTheDocument();
  });

  it('regression: no fixed height, no nested vertical scroll boxes, no dialog to edit', async () => {
    const user = userEvent.setup();
    const { container } = render(wrap());
    await screen.findByText('iris.csv');
    await user.click(await screen.findByRole('button', { name: 'Choose a transformation for age' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    for (const stage of ['columns', 'models', 'review'] as const) {
      await go(user, stage);
      const bad = [...container.querySelectorAll<HTMLElement>('*')].filter(
        (el) =>
          typeof el.className === 'string' &&
          /(^|\s)((sm|md|lg|xl|max-md):)?(overflow-y-(auto|scroll)|h-\[calc|max-h-\[calc)/.test(el.className),
      );
      expect(bad).toEqual([]);
    }
  });

  it('every part is one click away, keeps its place in the URL and can be linked to', async () => {
    const user = userEvent.setup();
    render(wrap(<Where />));
    await screen.findByText('iris.csv');
    expect(screen.getByTestId('stage-columns')).toHaveAttribute('aria-current', 'page');
    await go(user, 'review');
    expect(screen.getByTestId('where')).toHaveTextContent('?stage=review');
    expect(screen.getByRole('heading', { name: 'Review and run' })).toHaveFocus();
    await user.click(screen.getByRole('button', { name: 'Back: Models' }));
    expect(screen.getByTestId('where')).toHaveTextContent('?stage=models');
    expect(screen.getByRole('heading', { name: 'Which models to try' })).toHaveFocus();
    await user.click(screen.getByRole('button', { name: 'Back: Columns' }));
    expect(screen.getByRole('heading', { name: 'What to do with each column' })).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Next: Models' })).toBeInTheDocument();
  });

  it('a link to a part opens it', async () => {
    render(wrap(undefined, '?stage=models'));
    expect(await screen.findByRole('heading', { name: 'Which models to try' })).toBeInTheDocument();
  });

  it('moving between parts loses nothing', async () => {
    const user = userEvent.setup();
    render(wrap());
    await standardiseAge(user);
    await go(user, 'models');
    await user.click(await screen.findByRole('checkbox', { name: 'Logistic Regression' }));
    await go(user, 'columns');
    expect(screen.getByRole('button', { name: /Standardise, step 1: change it for age/ })).toBeInTheDocument();
    await go(user, 'review');
    expect(screen.getByText('Logistic Regression')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Step 1: Standardise. Open it', description: '' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Train 1 model' })).toBeEnabled();
    await go(user, 'models');
    expect(screen.getByRole('checkbox', { name: 'Logistic Regression' })).toBeChecked();
  });

  it('previews against the server, without saving', async () => {
    const user = userEvent.setup();
    render(wrap());
    await standardiseAge(user);
    await user.click(screen.getByRole('button', { name: /Standardise, step 1: change it for age/ }));
    await screen.findByText(/Tried on 150 sample rows/);
    expect(previewStepMock).toHaveBeenCalledTimes(1);
    const [id, body] = previewStepMock.mock.calls[0];
    expect(id).toBe('spec-1');
    expect(body).toMatchObject({
      steps: [expect.objectContaining({ type: 'standard_scaler', columns: ['age'] })],
      available_columns: { age: 'numeric' },
    });
    expect(body.step_id).toBe(body.steps[0].id);
    expect(updateSpecMock).not.toHaveBeenCalled();
  });

  describe('a whole step', () => {
    const STEP = { id: 's1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true };
    beforeEach(() => {
      getSpecMock.mockResolvedValue({ ...BASE_SPEC, steps: [STEP] });
      catalogMock.mockResolvedValue([
        ...CATALOG,
        { ...CATALOG[0], id: 'minmax_scaler', name: 'Min-Max Scaler' },
      ]);
    });
    const changeToMinMax = (user: ReturnType<typeof userEvent.setup>) =>
      user.selectOptions(screen.getByRole('combobox', { name: 'What this step does' }), 'Scale from 0 to 1');

    it('opens from the list in any part, in the URL, and can be redone', async () => {
      const user = userEvent.setup();
      render(wrap(<Where />));
      await screen.findByText('iris.csv');
      await go(user, 'models');
      await user.click(screen.getByRole('button', { name: /^Step 1: Standardise/ }));
      expect(screen.getByTestId('where')).toHaveTextContent('?stage=columns&step=s1');
      await changeToMinMax(user);
      expect(screen.queryByText('Unsaved changes')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'Save step' }));
      expect(screen.getByTestId('where')).toHaveTextContent('?stage=columns');
      expect(screen.getByRole('button', { name: /Scale from 0 to 1, step 1/ })).toBeInTheDocument();
      expect(screen.getByTestId('undo-toast')).toHaveTextContent('Step 1 updated.');
      await user.click(screen.getByRole('button', { name: 'Undo' }));
      expect(screen.getByRole('button', { name: /Standardise, step 1: change/ })).toBeInTheDocument();
    });

    it('Cancel throws the changes away', async () => {
      const user = userEvent.setup();
      render(wrap());
      await user.click(await screen.findByRole('button', { name: /^Step 1: Standardise/ }));
      await changeToMinMax(user);
      await user.click(screen.getByRole('button', { name: 'Cancel' }));
      expect(screen.getByRole('button', { name: /Standardise, step 1: change/ })).toBeInTheDocument();
      expect(screen.getByText('All changes saved')).toBeInTheDocument();
    });

    it('leaving it any other way keeps finished changes', async () => {
      const user = userEvent.setup();
      render(wrap());
      await user.click(await screen.findByRole('button', { name: /^Step 1: Standardise/ }));
      await changeToMinMax(user);
      await go(user, 'review');
      expect(screen.getByRole('button', { name: 'Step 1: Scale from 0 to 1. Open it', description: '' })).toBeInTheDocument();
    });

    it('unfinished changes wait, marked, and are not saved', async () => {
      const user = userEvent.setup();
      render(wrap());
      await user.click(await screen.findByRole('button', { name: /^Step 1: Standardise/ }));
      await user.click(screen.getByRole('button', { name: 'Select none' }));
      await user.click(screen.getByRole('button', { name: 'Back to all columns' }));
      expect(screen.getByTestId('step-list')).toHaveTextContent('Not finished');
      expect(screen.getByRole('button', { name: /Standardise, step 1: change/ })).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: /^Step 1: Standardise/ }));
      expect(screen.getByRole('checkbox', { name: 'age' })).not.toBeChecked();
    });

    it('deleting it can be undone, and is saved', async () => {
      const user = userEvent.setup();
      updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
      render(wrap());
      await user.click(await screen.findByRole('button', { name: 'Options for step 1' }));
      await user.click(screen.getByRole('menuitem', { name: 'Delete' }));
      expect(await screen.findByText('Unsaved changes')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'Undo' }));
      expect(screen.getByText('All changes saved')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'Options for step 1' }));
      await user.click(screen.getByRole('menuitem', { name: 'Delete' }));
      await user.click(screen.getByRole('button', { name: 'Save version' }));
      await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
      expect(updateSpecMock.mock.calls[0][1].steps).toEqual([]);
    });
  });

  it('shows the page header with the pipeline name', async () => {
    render(wrap());
    // The h1 is text-only: version select / pills live beside it, not inside.
    expect(await screen.findByRole('heading', { level: 1, name: BASE_SPEC.name })).toBeInTheDocument();
  });

  it('a change marks the pipeline unsaved; Save version persists it and moves to the new version', async () => {
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    const user = userEvent.setup();
    render(wrap());

    await standardiseAge(user);
    expect(await screen.findByText('Unsaved changes')).toBeInTheDocument();

    const saveBtn = screen.getByRole('button', { name: 'Save version' });
    expect(saveBtn).not.toBeDisabled();
    await user.click(saveBtn);

    await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
    const [id, body] = updateSpecMock.mock.calls[0];
    expect(id).toBe('spec-1');
    expect(body.steps).toHaveLength(1);
    expect(body.steps[0].type).toBe('standard_scaler');

    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith(
        '/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-2',
        { replace: true },
      ),
    );
  });

  it('saving keeps the part and the open step in the URL', async () => {
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    const user = userEvent.setup();
    render(wrap());
    await standardiseAge(user);
    await go(user, 'models');
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith(
        '/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-2?stage=models',
        { replace: true },
      ),
    );
  });

  it('Check saves unsaved edits first, then calls /validate excluding the target column', async () => {
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    validateSpecMock.mockResolvedValue({ valid: true, errors: [], remaining_columns: ['age'] });
    const user = userEvent.setup();
    render(wrap());

    await standardiseAge(user);
    await go(user, 'review');
    await user.click(screen.getByRole('button', { name: 'Check without running' }));

    await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
    await waitFor(() => expect(validateSpecMock).toHaveBeenCalled());
    const [validatedId, availableColumns] = validateSpecMock.mock.calls[0];
    expect(validatedId).toBe('spec-2');
    expect(availableColumns).toEqual({ age: 'numeric' });
    expect(await screen.findByText('All good: 1 column reaches the models.')).toBeInTheDocument();
  });

  it('Train saves the selection and dispatches a Run, staying on the editor', async () => {
    updateSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      id: 'spec-2',
      version: 2,
      model_selection: { mode: 'single', model_id: 'lr' },
    });
    executeSpecMock.mockResolvedValue({ id: 'run-1', status: 'queued' });
    const user = userEvent.setup();
    render(wrap());

    await pickAndTrain(user);

    await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
    await waitFor(() => expect(executeSpecMock).toHaveBeenCalled());
    expect(executeSpecMock).toHaveBeenCalledWith('spec-2', { data_source_id: 'src-1' });
    expect(updateSpecMock).toHaveBeenCalledWith(
      'spec-1',
      expect.objectContaining({
        model_selection: { mode: 'compare', models: [{ id: 'lr', mode: 'auto', params: {} }] },
      }),
    );

    // We stay on the studio while training: no navigation yet.
    expect(navigateMock).not.toHaveBeenCalledWith('/runs/run-1');
    expect(navigateMock).not.toHaveBeenCalledWith('/runs/run-1/results', expect.anything());
    // The training loading screen takes over the panel.
    expect(await screen.findByTestId('training-overlay')).toBeInTheDocument();
  });

  it('keeps the background chip across versions of the pipeline but drops it for another pipeline', async () => {
    const specs: Record<string, PipelineSpecRead> = {
      'spec-1': BASE_SPEC,
      'spec-2': { ...BASE_SPEC, id: 'spec-2', version: 2 },
      'spec-9': { ...BASE_SPEC, id: 'spec-9', family_id: 'fam-9', name: 'Other pipeline' },
    };
    getSpecMock.mockImplementation((id: string) => Promise.resolve(specs[id]));
    updateSpecMock.mockResolvedValue(specs['spec-2']);
    executeSpecMock.mockResolvedValue({ id: 'run-1', status: 'queued' });
    const user = userEvent.setup();
    const base = '/workspaces/ws-1/projects/proj-1/pipeline-studio';
    render(
      wrap(
        <>
          <Link to={`${base}/spec-2`}>same family</Link>
          <Link to={`${base}/spec-9`}>other pipeline</Link>
        </>,
      ),
    );

    await pickAndTrain(user);
    await user.click(await screen.findByRole('button', { name: 'Run in background' }));
    expect(await screen.findByTestId('training-chip')).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'same family' }));
    // Navigation is stubbed here, so the page is still on the version it saved
    // over: a push to the newer one is a move to another version and asks.
    await user.click(await screen.findByRole('button', { name: 'Leave without saving' }));
    await waitFor(() => expect(getSpecMock).toHaveBeenCalledWith('spec-2'));
    expect(screen.getByTestId('training-chip')).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'other pipeline' }));
    await waitFor(() => expect(getSpecMock).toHaveBeenCalledWith('spec-9'));
    await waitFor(() => expect(screen.queryByTestId('training-chip')).not.toBeInTheDocument());
  });

  it('shows every trial’s live status once a run is in flight', async () => {
    updateSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      id: 'spec-2',
      version: 2,
      model_selection: { mode: 'single', model_id: 'lr' },
    });
    executeSpecMock.mockResolvedValue({ id: 'run-1', status: 'queued' });
    runTrialsMock.mockResolvedValue({
      run_id: 'run-1',
      items: [
        makeTrial('t1', 'lr', 'succeeded'),
        makeTrial('t2', 'rf', 'running'),
        makeTrial('t3', 'dt', 'queued'),
      ],
    });
    const user = userEvent.setup();
    render(wrap());

    await pickAndTrain(user);

    const panel = await screen.findByTestId('training-overlay');
    await waitFor(() => expect(within(panel).getAllByText(/2 of 3/).length).toBeGreaterThan(0));
    expect(within(panel).getAllByText(/rf/).length).toBeGreaterThan(0);
  });

  it('surfaces a failed trial’s error instead of failing silently', async () => {
    updateSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      id: 'spec-2',
      version: 2,
      model_selection: { mode: 'single', model_id: 'lr' },
    });
    executeSpecMock.mockResolvedValue({ id: 'run-1', status: 'queued' });
    getRunMock.mockResolvedValue(makeRun('run-1', 'failed', 'run blew up'));
    runTrialsMock.mockResolvedValue({
      run_id: 'run-1',
      items: [
        makeTrial('t1', 'lr', 'succeeded'),
        makeTrial('t2', 'rf', 'failed', 'ValueError: y contains NaN'),
      ],
    });
    const user = userEvent.setup();
    render(wrap());

    await pickAndTrain(user);

    const panel = await screen.findByTestId('training-overlay');
    await waitFor(() => expect(within(panel).getByText('run blew up')).toBeInTheDocument());
    expect(within(panel).getByRole('button', { name: 'Back to algorithms' })).toBeInTheDocument();
  });

  it('adopts an already in-flight run when the Studio is reopened mid-execution', async () => {
    listForExperimentMock.mockResolvedValue([makeRun('run-9', 'running')]);
    getRunMock.mockResolvedValue(makeRun('run-9', 'running'));
    runTrialsMock.mockResolvedValue({ run_id: 'run-9', items: [] });
    render(wrap(undefined, '?stage=review'));

    expect(await screen.findByTestId('pipeline-run-status')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open full run/i })).toHaveAttribute(
      'href',
      '/runs/run-9',
    );
  });

  it('shows no live-status block when no run of this pipeline is in flight', async () => {
    listForExperimentMock.mockResolvedValue([makeRun('run-8', 'succeeded')]);
    render(wrap(undefined, '?stage=review'));

    expect(await screen.findByText('iris.csv')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See the latest results' })).toHaveAttribute(
      'href',
      '/runs/run-8?tab=leaderboard',
    );
    expect(screen.queryByTestId('pipeline-run-status')).not.toBeInTheDocument();
    expect(getRunMock).not.toHaveBeenCalled();
  });

  it('renders an error banner when Save fails', async () => {
    updateSpecMock.mockRejectedValue(new Error('save exploded'));
    const user = userEvent.setup();
    render(wrap());

    await standardiseAge(user);
    await user.click(screen.getByRole('button', { name: 'Save version' }));

    expect(await screen.findByText('save exploded')).toBeInTheDocument();
    // Navigation must not have happened on failure.
    expect(navigateMock).not.toHaveBeenCalledWith(
      expect.stringContaining('/pipeline-studio/'),
      expect.anything(),
    );
  });

  it('renders an error banner when Validate fails', async () => {
    validateSpecMock.mockRejectedValue(new Error('validate exploded'));
    const user = userEvent.setup();
    render(wrap(undefined, '?stage=review'));

    await user.click(await screen.findByRole('button', { name: 'Check without running' }));

    expect(await screen.findByText('validate exploded')).toBeInTheDocument();
  });

  it('renders an error banner when Execute fails', async () => {
    updateSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      id: 'spec-2',
      version: 2,
      model_selection: { mode: 'single', model_id: 'lr' },
    });
    executeSpecMock.mockRejectedValue(new Error('execute exploded'));
    const user = userEvent.setup();
    render(wrap());

    await pickAndTrain(user);

    expect(await screen.findByText('execute exploded')).toBeInTheDocument();
    expect(navigateMock).not.toHaveBeenCalledWith(expect.stringContaining('/runs/'));
  });

  it('surfaces a clear error when the spec carries no resolvable data source', async () => {
    getSpecMock.mockResolvedValue({ ...BASE_SPEC, data_source_id: null });
    render(wrap());

    expect(
      await screen.findByText(/no data source backs this pipeline.s dataset anymore/i),
    ).toBeInTheDocument();
    // Without a data source there is nothing to profile.
    expect(profileMock).not.toHaveBeenCalled();
  });

  it('uses the data_source_id off the spec response — no extra resolution round-trip', async () => {
    render(wrap());

    await waitFor(() => expect(profileMock).toHaveBeenCalledWith('src-1'));
  });

  it('a check that fails names the step, with a button that opens it', async () => {
    getSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      steps: [{ id: 's1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true }],
    });
    validateSpecMock.mockResolvedValue({
      valid: false,
      errors: [{ step_id: 's1', message: 'it would break' }],
      remaining_columns: [],
    });
    const user = userEvent.setup();
    render(wrap(<Where />, '?stage=review'));
    await user.click(await screen.findByRole('button', { name: 'Check without running' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('it would break');
    await user.click(within(alert).getByRole('button', { name: 'Open step 1' }));
    expect(screen.getByTestId('where')).toHaveTextContent('?stage=columns&step=s1');
    expect(screen.getByTestId('step-editor')).toBeInTheDocument();
  });

  it('flags a step that cannot run before anything is sent', async () => {
    getSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      steps: [{ id: 's1', type: 'standard_scaler', columns: ['ghost'], params: {}, enabled: true }],
    });
    render(wrap());
    expect(await screen.findByText('This column does not exist here: ghost.')).toBeInTheDocument();
    expect(screen.getByTestId('stage-columns')).toHaveAttribute('data-state', 'problem');
  });

  it('says in words why it cannot train yet', async () => {
    const user = userEvent.setup();
    render(wrap(undefined, '?stage=review'));
    const train = await screen.findByRole('button', { name: 'Train 0 models' });
    await screen.findByText('iris.csv');
    expect(train).toBeDisabled();
    expect(train).toHaveAccessibleDescription(/Select at least one algorithm to train/);
    await user.click(screen.getByRole('button', { name: 'Go to Models' }));
    expect(screen.getByRole('heading', { name: 'Which models to try' })).toBeInTheDocument();
  });

  it('moves to the saved version when Train saves but execute fails', async () => {
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    executeSpecMock.mockRejectedValue(new Error('execute exploded'));
    const user = userEvent.setup();
    render(wrap());

    await pickAndTrain(user);

    expect(await screen.findByText('execute exploded')).toBeInTheDocument();
    expect(navigateMock).toHaveBeenCalledWith(
      expect.stringContaining('/pipeline-studio/spec-2'),
      { replace: true },
    );
  });

  // ── Recommendations (in the rows; the full reasons in a folded card) ─

  const RECOMMENDED_STEP = {
    id: 'rec-step-1',
    type: 'standard_scaler',
    columns: ['age'],
    params: {},
    enabled: true,
  };
  const RECOMMENDATION_REASON =
    'age (skew=0.12, kurtosis=-0.35) — approximately normal distribution; StandardScaler recommended.';
  function mockOneRecommendation() {
    recommendationsMock.mockResolvedValue({
      data_source_id: 'src-1',
      target_column: 'target',
      recommendations: [
        { rule: 'standard_scaler_normal', step: RECOMMENDED_STEP, reasoning: RECOMMENDATION_REASON },
      ],
    });
  }

  const unfold = async (user: ReturnType<typeof userEvent.setup>) =>
    user.click(await screen.findByRole('button', { name: /recommendations/i, expanded: false }));

  it('fetches recommendations for the data source, holding out the target', async () => {
    render(wrap());
    await waitFor(() =>
      expect(recommendationsMock).toHaveBeenCalledWith('src-1', { target_column: 'target' }),
    );
    expect(await screen.findByText(/no transformations recommended/i)).toBeInTheDocument();
  });

  it('Accept applies it like a pick: local, with undo, saved with the version', async () => {
    mockOneRecommendation();
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    const user = userEvent.setup();
    render(wrap());

    await unfold(user);
    expect(await screen.findByText(RECOMMENDATION_REASON)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /accept standard scaler/i }));
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
    expect(screen.getByTestId('undo-toast')).toHaveTextContent('Applied to 1 column.');
    expect(await screen.findByText('Added')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /accept standard scaler/i })).not.toBeInTheDocument();
    expect(updateSpecMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
    expect(updateSpecMock.mock.calls[0][1].steps).toEqual([RECOMMENDED_STEP]);
  });

  it('Edit columns applies it and opens the whole step', async () => {
    mockOneRecommendation();
    const user = userEvent.setup();
    render(wrap(<Where />));

    await unfold(user);
    await user.click(await screen.findByRole('button', { name: /edit columns for standard scaler/i }));
    expect(screen.getByTestId('where')).toHaveTextContent('step=rec-step-1');
    expect(within(screen.getByTestId('step-editor')).getByRole('checkbox', { name: 'age' })).toBeChecked();
    expect(updateSpecMock).not.toHaveBeenCalled();
  });

  it('Dismiss hides the recommendation without saving', async () => {
    mockOneRecommendation();
    const user = userEvent.setup();
    render(wrap());

    expect(await screen.findByTestId('row-suggestion')).toBeInTheDocument();
    await unfold(user);
    await user.click(await screen.findByRole('button', { name: /dismiss standard scaler/i }));
    expect(screen.queryByTestId('row-suggestion')).not.toBeInTheDocument();
    expect(screen.queryByText(RECOMMENDATION_REASON)).not.toBeInTheDocument();
    expect(updateSpecMock).not.toHaveBeenCalled();
    // Persisted for the spec being edited (its family + data source, server-side).
    await waitFor(() => expect(dismissMock).toHaveBeenCalledTimes(1));
    expect(dismissMock.mock.calls[0][0]).toBe('spec-1');
  });

  it('the card with the full reasons starts folded', async () => {
    mockOneRecommendation();
    const user = userEvent.setup();
    render(wrap());

    const toggle = await screen.findByRole('button', { name: /recommendations/i, expanded: false });
    expect(await screen.findByText(RECOMMENDATION_REASON)).not.toBeVisible();
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText(RECOMMENDATION_REASON)).toBeVisible();
  });

  it('a failing recommendations endpoint does not break the editor', async () => {
    recommendationsMock.mockRejectedValue(new Error('recommendations exploded'));
    const user = userEvent.setup();
    render(wrap());

    expect(await screen.findByText(/could not load recommendations/i, {}, { timeout: 8000 })).toHaveTextContent(
      'recommendations exploded',
    );
    await standardiseAge(user);
    expect(screen.getByRole('button', { name: /Standardise, step 1/ })).toBeInTheDocument();
  });

  it('hides the pipeline assistant when no LLM provider is configured', async () => {
    render(wrap());
    await screen.findByText('iris.csv');
    await waitFor(() => expect(llmSettingsMock).toHaveBeenCalledWith('ws-1'));
    expect(screen.queryByRole('button', { name: /suggest a pipeline/i })).toBeNull();
  });

  it('accepting an assistant suggestion edits the pipeline locally without saving or running', async () => {
    llmSettingsMock.mockResolvedValue({
      id: 's',
      workspace_id: 'ws-1',
      provider: 'anthropic',
      base_url: null,
      model_name: 'claude-test',
      enabled: true,
      config: null,
      has_api_key: true,
      created_at: '',
      created_by: 'u',
    });
    const cfg = {
      steps: [
        { id: 'sug-1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true },
      ],
      algorithms: [{ id: 'lr', mode: 'auto', params: {} }],
    };
    suggestPipelineMock.mockResolvedValue({
      id: 'c-1',
      workspace_id: 'ws-1',
      project_id: 'proj-1',
      experiment_id: null,
      run_id: null,
      type: 'pipeline_recommendation',
      provider: 'anthropic',
      model_name: 'claude-test',
      prompt: '{}',
      response_json: {
        suggested_config_json: cfg,
        suggested_action: 'Scale age and train lr.',
        reasoning_summary: 'age is numeric with a wide range.',
        risk_flags: [],
      },
      generated_config_json: cfg,
      latency_ms: 1,
      error: null,
      created_at: '',
      created_by: 'u',
    });
    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByRole('button', { name: /suggest a pipeline/i }));
    expect(suggestPipelineMock).toHaveBeenCalledWith({ pipeline_spec_id: 'spec-1' });
    expect(await screen.findByText('age is numeric with a wide range.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Accept' }));

    expect(await screen.findByText('Unsaved changes')).toBeInTheDocument();
    expect(screen.getByTestId('stage-columns')).toHaveTextContent('1 step');
    expect(screen.getByTestId('stage-models')).toHaveTextContent('1 chosen');
    await waitFor(() => expect(recordDecisionMock).toHaveBeenCalledWith('c-1', 'accepted'));
    expect(updateSpecMock).not.toHaveBeenCalled();
    expect(executeSpecMock).not.toHaveBeenCalled();
  });
});

describe('<PipelineStudio> for a time-series pipeline', () => {
  beforeEach(() => {
    getExperimentMock.mockResolvedValue({
      id: 'exp-1',
      project_id: 'proj-1',
      name: 'pipeline-studio:My pipeline',
      task: 'time_series',
      target: 'target',
      setup_params: {},
      data_source_id: null,
      created_at: '',
      created_by: 'u',
      run_stats: RUN_STATS,
    });
    catalogMock.mockResolvedValue([
      {
        id: 'standard_scaler',
        name: 'Standard scaler',
        category: 'scaling',
        description: 'Z-score scale numeric columns.',
        applicable_dtypes: ['numeric'],
        param_schema: [],
        changes_columns: false,
        time_series_scopes: ['exogenous', 'target'],
      },
      {
        id: 'target_encoding',
        name: 'Target encoding',
        category: 'encoding',
        description: 'Needs the target as a label.',
        applicable_dtypes: ['categorical'],
        param_schema: [],
        changes_columns: false,
        time_series_scopes: [],
      },
    ]);
    llmSettingsMock.mockResolvedValue({
      id: 's',
      workspace_id: 'ws-1',
      provider: 'anthropic',
      base_url: null,
      model_name: 'claude-test',
      enabled: true,
      config: null,
      has_api_key: true,
      created_at: '',
      created_by: 'u',
    });
  });

  it('offers only time-series steps, explains the target/exogenous split and hides the assistant', async () => {
    const user = userEvent.setup();
    render(wrap());
    expect(await screen.findByTestId('forecast-steps-note')).toHaveTextContent(
      'a step on target transforms the series itself',
    );
    expect(screen.queryByText('Pipeline assistant')).not.toBeInTheDocument();
    await user.click(await screen.findByRole('button', { name: 'Choose a transformation for age' }));
    const picker = screen.getByTestId('operation-picker');
    expect(within(picker).getByRole('button', { name: /^Standardise/ })).toBeInTheDocument();
    expect(within(picker).queryByText('Average result per category')).not.toBeInTheDocument();
  });

  it('the target series can be transformed, the date index cannot', async () => {
    getSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      model_selection: { mode: 'single', forecast: { date_column: 'age' } },
    });
    render(wrap());
    expect(await screen.findByText(/It puts the series in order/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Choose a transformation for age' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Choose a transformation for target' })).toBeInTheDocument();
    expect(screen.getByText('Series to forecast')).toBeInTheDocument();
  });

  it('an auto-detected date column is the date index too, as the server decides at save', async () => {
    profileMock.mockResolvedValue({
      ...(await profileMock()),
      columns: [
        { ...(await profileMock()).columns[0], name: 'day', dtype: 'datetime64[ns]', kind: 'datetime' },
        (await profileMock()).columns[0],
        (await profileMock()).columns[1],
      ],
    });
    render(wrap());
    expect(await screen.findByText(/It puts the series in order/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Choose a transformation for day' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Choose a transformation for age' })).toBeInTheDocument();
  });

  it('validates with the target column included', async () => {
    validateSpecMock.mockResolvedValue({ valid: true, errors: [], remaining_columns: ['age'] });
    const user = userEvent.setup();
    render(wrap(undefined, '?stage=review'));
    await screen.findByText('iris.csv');
    await user.click(screen.getByRole('button', { name: 'Check without running' }));
    await waitFor(() => expect(validateSpecMock).toHaveBeenCalled());
    expect(validateSpecMock.mock.calls[0][1]).toEqual({ age: 'numeric', target: 'numeric' });
  });
});

describe('<PipelineStudio> for a viewer', () => {
  it('is read-only: no edits, no saving, no training', async () => {
    accessMock.mockResolvedValue({ can_edit: false, can_manage: false });
    const user = userEvent.setup();
    render(wrap());
    expect(await screen.findByTestId('read-only-note')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Choose a transformation for age' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Save version' })).toBeDisabled();
    await go(user, 'review');
    expect(screen.getByRole('button', { name: /^Train/ })).toBeDisabled();
    expect(screen.getByText('Only project editors can train.')).toBeInTheDocument();
  });

  it('cannot change a step from its chip, nor an algorithm card', async () => {
    accessMock.mockResolvedValue({ can_edit: false, can_manage: false });
    getSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      steps: [{ id: 's1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true }],
      model_selection: { mode: 'compare', models: [{ id: 'lr', mode: 'auto', params: {} }] },
    });
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: /Standardise, step 1: change it for age/ }));
    const panel = await screen.findByTestId('column-op-panel');
    expect(within(panel).getByRole('combobox', { name: 'Transformation' })).toBeDisabled();
    expect(within(panel).getByRole('button', { name: /^Remove Standardise/ })).toBeDisabled();
    await go(user, 'models');
    expect(await screen.findByRole('button', { name: 'Remove Logistic Regression' })).toBeDisabled();
  });

  it('an editor sees no read-only note', async () => {
    render(wrap());
    await screen.findByText('iris.csv');
    expect(screen.queryByTestId('read-only-note')).toBeNull();
  });
});
