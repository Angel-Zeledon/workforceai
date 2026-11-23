import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PipelineStudio } from './PipelineStudio';
import type { PipelineSpecRead } from '@/api/types';

// The wizard flows click through four slides; give them room on a busy machine.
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

/** Add a Standard scaler on `age` through the four wizard slides. */
async function addScalerStep(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: /add (your first )?step/i }));
  const wizard = screen.getByRole('dialog', { name: 'Add a transformation' });
  await user.click(within(wizard).getByRole('checkbox', { name: /^age/ }));
  await user.click(within(wizard).getByRole('button', { name: /^next$/i }));
  await user.click(within(wizard).getByRole('radio', { name: /standard scaler/i }));
  await user.click(within(wizard).getByRole('button', { name: /^next$/i }));
  await user.click(within(wizard).getByRole('button', { name: /^next$/i }));
  await within(wizard).findByText(/fitted on/i);
  await user.click(within(wizard).getByRole('button', { name: /add to pipeline/i }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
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

function wrap(extra?: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter
        initialEntries={['/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-1']}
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
  catalogMock.mockResolvedValue([
    {
      id: 'standard_scaler',
      name: 'Standard scaler',
      category: 'scaling',
      description: 'Z-score scale numeric columns.',
      applicable_dtypes: ['numeric'],
      param_schema: [],
      changes_columns: false,
    },
  ]);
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
  it('renders the dataset, the recipe rail and the model-selection summary', async () => {
    render(wrap());
    expect(await screen.findByText('iris.csv')).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Pipeline steps' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: /add your first step/i })).toBeInTheDocument();
    expect(screen.getByText('Pick an algorithm')).toBeInTheDocument();
    // Execute is disabled until a model is picked.
    expect(screen.getByRole('button', { name: /^execute$/i })).toBeDisabled();
  });

  it('regression: the editor has no fixed height and no nested vertical scroll boxes', async () => {
    const user = userEvent.setup();
    const { container } = render(wrap());
    await screen.findByText('iris.csv');
    await user.click(await screen.findByRole('button', { name: /add your first step/i }));
    const studio = container.firstElementChild as HTMLElement;
    expect(studio.className).not.toMatch(/h-\[calc/);
    // Only the phone sheet body may scroll (max-md:overflow-y-auto); nothing
    // scrolls vertically on its own on desktop.
    const scrollers = [...container.querySelectorAll<HTMLElement>('*')].filter(
      (el) =>
        typeof el.className === 'string' &&
        /(^|\s)((sm|md|lg|xl):)?overflow-y-(auto|scroll)/.test(el.className),
    );
    expect(scrollers).toEqual([]);
    const wizard = screen.getByTestId('step-wizard');
    expect(wizard.className).toContain('max-md:fixed');
    expect(wizard.className).toContain('max-md:inset-0');
  });

  it('wizard: dialog semantics, focus moves in, Escape closes and restores focus', async () => {
    const user = userEvent.setup();
    render(wrap());
    const addBtn = await screen.findByRole('button', { name: /add your first step/i });
    await user.click(addBtn);
    const wizard = screen.getByRole('dialog', { name: 'Add a transformation' });
    await waitFor(() =>
      expect(within(wizard).getByRole('heading', { name: /which columns/i })).toHaveFocus(),
    );
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(addBtn).toHaveFocus();
  });

  it('the target column is offered but blocked with the reason', async () => {
    const user = userEvent.setup();
    render(wrap());
    await screen.findByText('iris.csv');
    await user.click(await screen.findByRole('button', { name: /add your first step/i }));
    const target = screen.getByRole('checkbox', { name: /^target/ });
    expect(target).toBeDisabled();
    expect(target).toHaveAccessibleDescription(/the model predicts it/i);
  });

  it('previews the unsaved step against the server, without saving', async () => {
    const user = userEvent.setup();
    render(wrap());
    await screen.findByText('iris.csv');
    await addScalerStep(user);
    expect(previewStepMock).toHaveBeenCalledTimes(1);
    const [id, body] = previewStepMock.mock.calls[0];
    expect(id).toBe('spec-1');
    expect(body).toMatchObject({
      steps: [expect.objectContaining({ type: 'standard_scaler', columns: ['age'] })],
      available_columns: { age: 'numeric' },
    });
    expect(body.step_id).toBe(body.steps[0].id);
    expect(updateSpecMock).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Edit step 1: Standard scaler' })).toBeInTheDocument();
  });

  it('editing a step from the rail reopens the wizard; removing it is saved', async () => {
    const user = userEvent.setup();
    getSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      steps: [{ id: 's1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true }],
    });
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    render(wrap());
    await user.click(await screen.findByRole('button', { name: 'Edit step 1: Standard scaler' }));
    const wizard = screen.getByRole('dialog', { name: 'Edit step 1: Standard scaler' });
    expect(within(wizard).getByRole('checkbox', { name: /^age/ })).toBeChecked();
    await user.click(within(wizard).getByRole('button', { name: /^close$/i }));
    await user.click(screen.getByRole('button', { name: 'Remove Standard scaler' }));
    expect(await screen.findByText(/unsaved changes/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
    expect(updateSpecMock.mock.calls[0][1].steps).toEqual([]);
  });

  it('shows the page header with the pipeline name', async () => {
    render(wrap());
    // The h1 is text-only: version select / pills live beside it, not inside.
    expect(await screen.findByRole('heading', { level: 1, name: BASE_SPEC.name })).toBeInTheDocument();
  });

  it('adding a step marks the pipeline dirty; Save persists it and navigates to the new version', async () => {
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    const user = userEvent.setup();
    render(wrap());

    await addScalerStep(user);
    expect(await screen.findByText(/unsaved changes/i)).toBeInTheDocument();

    const saveBtn = screen.getByRole('button', { name: /^save$/i });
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

  it('Validate saves unsaved edits first, then calls /validate excluding the target column', async () => {
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    validateSpecMock.mockResolvedValue({ valid: true, errors: [], remaining_columns: ['age'] });
    const user = userEvent.setup();
    render(wrap());

    await addScalerStep(user);
    await user.click(screen.getByRole('button', { name: /^validate$/i }));

    await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
    await waitFor(() => expect(validateSpecMock).toHaveBeenCalled());
    const [validatedId, availableColumns] = validateSpecMock.mock.calls[0];
    expect(validatedId).toBe('spec-2');
    expect(availableColumns).toEqual({ age: 'numeric' });
    expect(await screen.findByText(/valid — 1 column remain/i)).toBeInTheDocument();
  });

  it('Train saves the selection, and dispatches a Run, staying on the canvas', async () => {
    updateSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      id: 'spec-2',
      version: 2,
      model_selection: { mode: 'single', model_id: 'lr' },
    });
    executeSpecMock.mockResolvedValue({ id: 'run-1', status: 'queued' });
    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByText('Pick an algorithm'));
    await user.click(screen.getByRole('checkbox', { name: 'Logistic Regression' }));
    await user.click(screen.getByRole('button', { name: /^train 1 algorithm$/i }));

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

    await user.click(await screen.findByText('Pick an algorithm'));
    await user.click(screen.getByRole('checkbox', { name: 'Logistic Regression' }));
    await user.click(screen.getByRole('button', { name: /^train 1 algorithm$/i }));
    await user.click(await screen.findByRole('button', { name: 'Run in background' }));
    expect(await screen.findByTestId('training-chip')).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'same family' }));
    await waitFor(() => expect(getSpecMock).toHaveBeenCalledWith('spec-2'));
    expect(screen.getByTestId('training-chip')).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'other pipeline' }));
    await waitFor(() => expect(getSpecMock).toHaveBeenCalledWith('spec-9'));
    await waitFor(() => expect(screen.queryByTestId('training-chip')).not.toBeInTheDocument());
  });

  it('shows every trial’s live status on the model-selection block once a run is in flight', async () => {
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

    await user.click(await screen.findByText('Pick an algorithm'));
    await user.click(screen.getByRole('checkbox', { name: 'Logistic Regression' }));
    await user.click(screen.getByRole('button', { name: /^train 1 algorithm$/i }));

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

    await user.click(await screen.findByText('Pick an algorithm'));
    await user.click(screen.getByRole('checkbox', { name: 'Logistic Regression' }));
    await user.click(screen.getByRole('button', { name: /^train 1 algorithm$/i }));

    const panel = await screen.findByTestId('training-overlay');
    await waitFor(() => expect(within(panel).getByText('run blew up')).toBeInTheDocument());
    expect(within(panel).getByRole('button', { name: 'Back to algorithms' })).toBeInTheDocument();
  });

  it('adopts an already in-flight run when the Studio is reopened mid-execution', async () => {
    listForExperimentMock.mockResolvedValue([makeRun('run-9', 'running')]);
    getRunMock.mockResolvedValue(makeRun('run-9', 'running'));
    runTrialsMock.mockResolvedValue({ run_id: 'run-9', items: [] });
    render(wrap());

    expect(await screen.findByTestId('pipeline-run-status')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open full run/i })).toHaveAttribute(
      'href',
      '/runs/run-9',
    );
  });

  it('shows no live-status block when no run of this pipeline is in flight', async () => {
    listForExperimentMock.mockResolvedValue([makeRun('run-8', 'succeeded')]);
    render(wrap());

    expect(await screen.findByText('iris.csv')).toBeInTheDocument();
    expect(screen.queryByTestId('pipeline-run-status')).not.toBeInTheDocument();
    expect(getRunMock).not.toHaveBeenCalled();
  });

  it('renders an error banner when Save fails', async () => {
    updateSpecMock.mockRejectedValue(new Error('save exploded'));
    const user = userEvent.setup();
    render(wrap());

    await addScalerStep(user);
    await user.click(screen.getByRole('button', { name: /^save$/i }));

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
    render(wrap());

    await user.click(await screen.findByRole('button', { name: /^validate$/i }));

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

    await user.click(await screen.findByText('Pick an algorithm'));
    await user.click(screen.getByRole('checkbox', { name: 'Logistic Regression' }));
    await user.click(screen.getByRole('button', { name: /^train 1 algorithm$/i }));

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

  it('links the stepper Results step to the latest run results page', async () => {
    listForExperimentMock.mockResolvedValue([makeRun('run-9', 'succeeded')]);
    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByText('Pick an algorithm'));
    expect(await screen.findByRole('link', { name: /Results/ })).toHaveAttribute(
      'href',
      '/runs/run-9?tab=leaderboard',
    );
  });

  it('moves to the saved version when Train saves but execute fails', async () => {
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    executeSpecMock.mockRejectedValue(new Error('execute exploded'));
    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByText('Pick an algorithm'));
    await user.click(screen.getByRole('checkbox', { name: 'Logistic Regression' }));
    await user.click(screen.getByRole('button', { name: /^train 1 algorithm$/i }));

    expect(await screen.findByText('execute exploded')).toBeInTheDocument();
    expect(navigateMock).toHaveBeenCalledWith(
      expect.stringContaining('/pipeline-studio/spec-2'),
      { replace: true },
    );
  });

  // ── Recommendations (collapsible card in the canvas column) ─────────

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

  it('fetches recommendations for the data source, holding out the target', async () => {
    render(wrap());
    await waitFor(() =>
      expect(recommendationsMock).toHaveBeenCalledWith('src-1', { target_column: 'target' }),
    );
    expect(await screen.findByText(/no transformations recommended/i)).toBeInTheDocument();
  });

  it('Accept appends the engine step into the PATCH and navigates to the new version', async () => {
    mockOneRecommendation();
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    const user = userEvent.setup();
    render(wrap());

    expect(await screen.findByText(RECOMMENDATION_REASON)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /accept standard scaler/i }));

    await waitFor(() => expect(updateSpecMock).toHaveBeenCalled());
    const [id, body] = updateSpecMock.mock.calls[0];
    expect(id).toBe('spec-1');
    expect(body.steps).toEqual([RECOMMENDED_STEP]);
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith(
        '/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-2',
        { replace: true },
      ),
    );
  });

  it('Accepting twice adds the step once and shows it as Added', async () => {
    mockOneRecommendation();
    updateSpecMock.mockResolvedValue({ ...BASE_SPEC, id: 'spec-2', version: 2 });
    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByRole('button', { name: /accept standard scaler/i }));
    expect(await screen.findByText('Added')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /accept standard scaler/i })).not.toBeInTheDocument();
    await waitFor(() => expect(updateSpecMock).toHaveBeenCalledTimes(1));
    expect(updateSpecMock.mock.calls[0][1].steps).toHaveLength(1);
  });

  it('Edit columns opens the wizard on the recommended step; it is added only when finished', async () => {
    mockOneRecommendation();
    const user = userEvent.setup();
    render(wrap());

    await user.click(
      await screen.findByRole('button', { name: /edit columns for standard scaler/i }),
    );
    const wizard = screen.getByRole('dialog', { name: 'Add a transformation' });
    expect(within(wizard).getByRole('checkbox', { name: /^age/ })).toBeChecked();
    expect(screen.queryByText(/unsaved changes/i)).not.toBeInTheDocument();
    await user.click(within(wizard).getByRole('button', { name: /^next$/i }));
    expect(within(wizard).getByRole('radio', { name: /standard scaler/i })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    await user.click(within(wizard).getByRole('button', { name: /^next$/i }));
    await user.click(within(wizard).getByRole('button', { name: /^next$/i }));
    await user.click(await within(wizard).findByRole('button', { name: /add to pipeline/i }));
    expect(await screen.findByText(/unsaved changes/i)).toBeInTheDocument();
    expect(updateSpecMock).not.toHaveBeenCalled();
    // The recommendation's step id is kept, so the card shows it as Added.
    expect(await screen.findByText('Added')).toBeInTheDocument();
  });

  it('Dismiss hides the recommendation without saving', async () => {
    mockOneRecommendation();
    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByRole('button', { name: /dismiss standard scaler/i }));
    expect(screen.queryByText(RECOMMENDATION_REASON)).not.toBeInTheDocument();
    expect(updateSpecMock).not.toHaveBeenCalled();
    // Persisted for the spec being edited (its family + data source, server-side).
    await waitFor(() => expect(dismissMock).toHaveBeenCalledTimes(1));
    expect(dismissMock.mock.calls[0][0]).toBe('spec-1');
  });

  it('the card collapses and expands from its header button', async () => {
    mockOneRecommendation();
    const user = userEvent.setup();
    render(wrap());

    await screen.findByText(RECOMMENDATION_REASON);
    const toggle = screen.getByRole('button', { name: /recommendations/i, expanded: true });
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(RECOMMENDATION_REASON)).not.toBeVisible();
    await user.click(toggle);
    expect(screen.getByText(RECOMMENDATION_REASON)).toBeVisible();
  });

  it('surfaces a failing recommendations endpoint without breaking the canvas or the stepper', async () => {
    recommendationsMock.mockRejectedValue(new Error('recommendations exploded'));
    const user = userEvent.setup();
    render(wrap());

    expect(await screen.findByText(/could not load recommendations/i)).toHaveTextContent(
      'recommendations exploded',
    );
    // Algorithms step still opens (the panel gives way to it).
    await user.click(await screen.findByText('Pick an algorithm'));
    expect(await screen.findByRole('button', { name: /^train/i })).toBeInTheDocument();
    expect(screen.queryByTestId('recommendations-panel')).not.toBeInTheDocument();
  });
  it('hides the pipeline assistant when no LLM provider is configured', async () => {
    render(wrap());
    await screen.findByText('iris.csv');
    await waitFor(() => expect(llmSettingsMock).toHaveBeenCalledWith('ws-1'));
    expect(screen.queryByRole('button', { name: /suggest a pipeline/i })).toBeNull();
  });

  it('accepting an assistant suggestion edits the canvas locally without saving or running', async () => {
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

    expect(await screen.findByText(/unsaved changes/i)).toBeInTheDocument();
    expect(screen.getByText('(1 step)')).toBeInTheDocument();
    // The model-selection block now summarises the suggested algorithm.
    expect(screen.queryByText('Pick an algorithm')).toBeNull();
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
    await screen.findByText('iris.csv');
    await user.click(await screen.findByRole('button', { name: /add your first step/i }));
    await user.click(screen.getByRole('checkbox', { name: /^age/ }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    expect(screen.getByRole('radio', { name: /standard scaler/i })).toBeInTheDocument();
    expect(screen.queryByText('Target encoding')).not.toBeInTheDocument();
  });

  it('keeps the target series selectable alone and blocks the date index column', async () => {
    getSpecMock.mockResolvedValue({
      ...BASE_SPEC,
      model_selection: { mode: 'single', forecast: { date_column: 'age' } },
    });
    const user = userEvent.setup();
    render(wrap());
    await screen.findByText('iris.csv');
    await user.click(await screen.findByRole('button', { name: /add your first step/i }));
    const age = screen.getByRole('checkbox', { name: /^age/ });
    expect(age).toBeDisabled();
    expect(age).toHaveAccessibleDescription(/date index/i);
    const target = screen.getByRole('checkbox', { name: /^target/ });
    expect(target).toBeEnabled();
    expect(target).toHaveAccessibleName(/target series/);
  });

  it('validates with the target column included', async () => {
    validateSpecMock.mockResolvedValue({ valid: true, errors: [], remaining_columns: ['age'] });
    const user = userEvent.setup();
    render(wrap());
    await screen.findByText('iris.csv');
    await user.click(screen.getByRole('button', { name: /^validate$/i }));
    await waitFor(() => expect(validateSpecMock).toHaveBeenCalled());
    expect(validateSpecMock.mock.calls[0][1]).toEqual({ age: 'numeric', target: 'numeric' });
  });
});
