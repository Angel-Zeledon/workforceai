/**
 * No-raw-literal coverage for Pipeline Studio (namespace `studio`): the list
 * page with its dialogs and templates gallery, the editor in its main states,
 * and the studio components rendered on their own (assistant, run status,
 * fitted-pipeline diagram, step param inputs). Child components owned by
 * other groups are mocked so only `studio` strings are under test.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { PipelineStudio } from '@/pages/PipelineStudio';
import { PipelineStudioList } from '@/pages/PipelineStudioList';
import { PipelineAssistantPanel } from '@/components/PipelineAssistantPanel';
import { PipelineStudioRunStatus } from '@/components/PipelineStudioRunStatus';
import { PipelineDiagram } from '@/components/PipelineDiagram';
import { StepParamInput } from '@/components/StepParamInput';
import type { PipelineNode, PipelineSpecRead, StepCard } from '@/api/types';
import { setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const api = vi.hoisted(() => ({
  getSpec: vi.fn(),
  listSpecs: vi.fn(),
  updateSpec: vi.fn(),
  validateSpec: vi.fn(),
  executeSpec: vi.fn(),
  versions: vi.fn(),
  getExperiment: vi.fn(),
  listExperiments: vi.fn(),
  catalog: vi.fn(),
  models: vi.fn(),
  metrics: vi.fn(),
  profile: vi.fn(),
  listDataSources: vi.fn(),
  listRuns: vi.fn(),
  getRun: vi.fn(),
  llmSettings: vi.fn(),
  suggest: vi.fn(),
  recordDecision: vi.fn(),
  listTemplates: vi.fn(),
  getWs: vi.fn(),
  getProject: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  autofeApi: {},
  pipelineSpecsApi: {
    get: api.getSpec,
    listForProject: api.listSpecs,
    update: api.updateSpec,
    validate: api.validateSpec,
    previewStep: () => Promise.resolve({ status: 'unavailable' }),
    recommendationDismissals: () => Promise.resolve({ rules: [] }),
    execute: api.executeSpec,
    versions: api.versions,
    clone: vi.fn(),
    remove: vi.fn(),
    saveAsTemplate: vi.fn(),
    create: vi.fn(),
  },
  pipelineTemplatesApi: { list: api.listTemplates, remove: vi.fn(), createPipeline: vi.fn() },
  experimentsApi: { get: api.getExperiment, list: api.listExperiments },
  pipelineStepsApi: { catalog: api.catalog },
  describeApi: { models: api.models, metrics: api.metrics },
  dataSourcesApi: {
    profile: api.profile,
    list: api.listDataSources,
    recommendations: () => Promise.resolve({ recommendations: [] }),
  },
  datasetsApi: { list: vi.fn(), refresh: vi.fn() },
  runsApi: { listForExperiment: api.listRuns, get: api.getRun },
  llmApi: { getSettings: api.llmSettings, suggestPipeline: api.suggest, recordDecision: api.recordDecision },
  workspacesApi: { get: api.getWs },
  projectsApi: { get: api.getProject },
}));

// Owned by other groups: covered by their own no-literal tests.
vi.mock('@/components/RecommendationsPanel', () => ({ RecommendationsPanel: () => null }));
vi.mock('@/components/TrainingOverlay', () => ({ TrainingOverlay: () => null }));
vi.mock('@/components/TrainingChart', () => ({ TrainingChart: () => null }));
vi.mock('@/components/TrainingChip', () => ({ TrainingChip: () => null }));
vi.mock('@/components/CommentsPanel', () => ({ CommentsPanel: () => null }));
vi.mock('@/components/WorkerLoadCard', () => ({ WorkerLoadCard: () => null }));
vi.mock('@/components/AlgorithmsStep', () => ({ AlgorithmsStep: () => null }));
vi.mock('@/components/doctor/DataDoctor', () => ({ DataDoctor: () => null }));
vi.mock('@/components/llmvs/LlmCandidatesPanel', () => ({ LlmCandidatesPanel: () => null }));
vi.mock('@/components/preflight/PreflightPanel', () => ({ PreflightPanel: () => null })); // asks its own API

const SPEC: PipelineSpecRead = {
  id: 'spec-1',
  experiment_id: 'exp-1',
  dataset_id: 'ds-1',
  data_source_id: 'src-1',
  name: 'My pipeline',
  family_id: 'fam-1',
  version: 2,
  steps: [],
  model_selection: { mode: 'single' },
  created_at: '2026-11-12T10:00:00Z',
  created_by: 'u',
};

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

function experiment(task: string) {
  return {
    id: 'exp-1',
    project_id: 'proj-1',
    name: 'pipeline-studio:My pipeline',
    task,
    target: 'target',
    setup_params: {},
    data_source_id: null,
    created_at: '',
    created_by: 'u',
    run_stats: RUN_STATS,
  };
}

function column(name: string, kind: string) {
  return {
    name,
    dtype: 'int64',
    kind,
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
  };
}

const CATALOG: StepCard[] = [
  {
    id: 'standard_scaler',
    name: 'Standard scaler',
    category: 'scaling',
    description: 'Z-score scale numeric columns.',
    applicable_dtypes: ['numeric'],
    param_schema: [
      { name: 'with_mean', kind: 'bool', default: true, required: false, group: '', description: '' },
    ],
    changes_columns: false,
    time_series_scopes: ['exogenous', 'target'],
  },
  {
    id: 'text_tfidf',
    name: 'TF-IDF',
    category: 'text',
    description: 'Vectorise text.',
    applicable_dtypes: ['text'],
    param_schema: [],
    changes_columns: true,
    available: false,
    requires_extra: 'text',
  },
] as unknown as StepCard[];

function makeRun(id: string, status: string) {
  return {
    id,
    experiment_id: 'exp-1',
    project_id: 'proj-1',
    workspace_id: 'ws-1',
    status,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    error: null,
    leaderboard: null,
    metrics_summary: null,
    snapshot: { task: 'classification' },
    created_at: '2026-11-12T10:00:00Z',
    created_by: 'u',
  };
}

function Providers({ path, children }: { path: string; children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
    </QueryClientProvider>
  );
}

const EDITOR_PATH = '/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-1';
const LIST_PATH = '/workspaces/ws-1/projects/proj-1/pipeline-studio';

function editor(search = '') {
  return (
    <Providers path={`${EDITOR_PATH}${search}`}>
      <Routes>
        <Route path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId" element={<PipelineStudio />} />
      </Routes>
    </Providers>
  );
}

function list() {
  return (
    <Providers path={LIST_PATH}>
      <Routes>
        <Route path="/workspaces/:wsId/projects/:projectId/pipeline-studio" element={<PipelineStudioList />} />
      </Routes>
    </Providers>
  );
}

/** API data shown verbatim (names, ids, column kinds, dates). */
// Side panels that ask APIs this test does not serve show the client's "no connection" sentence,
// which errorMessage() takes from the global i18n (not the pseudo-locale). It is not a literal of this page.
const NO_SERVER = /We could not reach the server\..*/;
const DATA = [
  // A run: when, how long, what it predicts and its raw request.
  /(?:· )?[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M(?: ·)?/,
  /\d+h \d+m/,
  'target ·',
  'task',
  'classification',
  'My pipeline',
  'iris.csv',
  'Standard scaler',
  'Z-score scale numeric columns.',
  'TF-IDF',
  'Vectorise text.',
  'Logistic Regression',
  'age',
  'target',
  'numeric',
  'with_mean',
  'Churn recipe',
  'Demo',
  'Project 1',
  'Scaling starter',
  'run-0001',
  /^[A-Z][a-z]{2} \d{1,2}, \d{4}$/,
];

beforeEach(() => {
  vi.clearAllMocks();
  api.getSpec.mockResolvedValue(SPEC);
  api.getExperiment.mockResolvedValue(experiment('classification'));
  api.profile.mockResolvedValue({
    name: 'iris.csv',
    shape: { rows: 1500, cols: 3 },
    memory_bytes: 0,
    duplicates: 0,
    missing_total: 0,
    missing_pct: 0,
    type_counts: {},
    columns: [column('age', 'numeric'), column('target', 'numeric')],
    correlations: null,
    warnings: [],
    sample: [],
  });
  api.catalog.mockResolvedValue(CATALOG);
  api.models.mockResolvedValue([{ id: 'lr', name: 'Logistic Regression', task: 'classification' }]);
  api.metrics.mockResolvedValue([]);
  api.versions.mockResolvedValue([SPEC, { ...SPEC, id: 'spec-0', version: 1 }]);
  api.listRuns.mockResolvedValue([makeRun('run-0001-aaaa', 'succeeded')]);
  api.getRun.mockResolvedValue(makeRun('run-0001-aaaa', 'running'));
  api.llmSettings.mockResolvedValue(null);
  api.validateSpec.mockResolvedValue({ valid: true, errors: [], remaining_columns: ['age'] });
  api.getWs.mockResolvedValue({ id: 'ws-1', name: 'Demo' });
  api.getProject.mockResolvedValue({ id: 'proj-1', name: 'Project 1' });
  api.listExperiments.mockResolvedValue([experiment('classification')]);
  api.listDataSources.mockResolvedValue([]);
  api.listTemplates.mockResolvedValue([]);
  api.listSpecs.mockResolvedValue([]);
});

describe('no raw literals: Pipeline Studio editor', () => {
  it('columns: dataset, board, picker and an open operation', async () => {
    const user = userEvent.setup();
    renderPseudo(editor());
    expect(await screen.findByText('iris.csv')).toBeInTheDocument();
    expect(await screen.findByText(/⟦1,500 rows⟧ · ⟦3 cols⟧/)).toBeInTheDocument();
    await user.click(await screen.findByRole('button', { name: pseudo('Choose a transformation for age') }));
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(
      within(screen.getByTestId('operation-picker')).getByRole('button', { name: /Standardise/ }),
    );
    await user.click(await screen.findByRole('button', { name: pseudo('⟦Standardise⟧, step 1: change it for age') }));
    expect(screen.getByTestId('column-op-panel')).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: pseudo('Step 1: ⟦Standardise⟧. Open it') }));
    expect(screen.getByTestId('step-editor')).toBeInTheDocument();
    expect(screen.getByTestId('save-status')).not.toHaveAttribute('data-phase', 'version');
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('review: summary, earlier runs and a good check', async () => {
    const user = userEvent.setup();
    renderPseudo(editor('?step=train'));
    expect(await screen.findByText('iris.csv')).toBeInTheDocument();
    expect(screen.getByText(pseudo('succeeded'))).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: pseudo('Check without running') }));
    expect(await screen.findByText(pseudo('All good: 1 column reaches the models.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...DATA, NO_SERVER] });
  });

  it('models', async () => {
    renderPseudo(editor('?step=models'));
    expect(await screen.findByText(pseudo('Which models to try'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('a check with errors', async () => {
    api.validateSpec.mockResolvedValue({
      valid: false,
      errors: [{ step_id: 'x', message: 'bad' }],
      remaining_columns: [],
    });
    const user = userEvent.setup();
    renderPseudo(editor('?step=train'));
    await screen.findByText('iris.csv');
    await user.click(screen.getByRole('button', { name: pseudo('Check without running') }));
    expect(await screen.findByText(pseudo('1 step needs a fix:'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...DATA, NO_SERVER, 'bad'] });
  });

  it('a time-series pipeline shows the forecast steps note', async () => {
    api.getExperiment.mockResolvedValue(experiment('time_series'));
    renderPseudo(editor());
    const note = await screen.findByTestId('forecast-steps-note');
    expect(note.textContent).toContain('target');
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('missing spec', async () => {
    api.getSpec.mockRejectedValue(new Error(''));
    renderPseudo(editor());
    // `errorMessage` speaks the app's own language, not the pseudo-locale's.
    expect(await screen.findByText('Something went wrong.')).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Something went wrong.'] });
  });
});

describe('no raw literals: Pipeline Studio list', () => {
  it('empty state, then the create dialog', async () => {
    const user = userEvent.setup();
    renderPseudo(list());
    expect(await screen.findByText(pseudo('No pipelines yet'))).toBeInTheDocument();
    expect(await screen.findByText(pseudo('No templates yet. Use "Save as template" on a pipeline above to reuse its steps and model selection.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: pseudo('Create your first pipeline') }));
    expect(await screen.findByText(pseudo('No data sources in this workspace yet — add one first.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('a pipeline row, its dialogs and the templates gallery', async () => {
    api.listSpecs.mockResolvedValue([
      {
        ...SPEC,
        name: 'Churn recipe',
        steps: [{ id: 's1', type: 'standard_scaler', columns: [], params: {}, enabled: true }],
      },
    ]);
    api.listTemplates.mockResolvedValue([
      { id: 'tpl-1', name: 'Scaling starter', task: 'regression', steps: [], model_selection: { mode: 'single' } },
    ]);
    const user = userEvent.setup();
    renderPseudo(list());
    expect(await screen.findByText('Churn recipe')).toBeInTheDocument();
    expect(await screen.findByText(pseudo('classification'))).toBeInTheDocument();
    expect(screen.getByText(pseudo('1 step'))).toBeInTheDocument();
    expect(await screen.findByText(pseudo(`${pseudo('regression')} · 0 steps`))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });

    await user.click(screen.getByRole('button', { name: pseudo('Duplicate Churn recipe') }));
    expect(await screen.findByText(pseudo('Same dataset as the original'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: pseudo('Cancel') }));

    await user.click(screen.getByRole('button', { name: pseudo('Delete Churn recipe') }));
    expect(await screen.findByText(pseudo('"Churn recipe" and all of its versions will be removed from the list. Existing runs keep their own snapshots.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: pseudo('Cancel') }));

    await user.click(screen.getByRole('button', { name: pseudo('Use template') }));
    expect(await screen.findByText(pseudo('Use "Scaling starter"'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
  });
});

describe('no raw literals: studio components', () => {
  it('pipeline assistant with a suggestion diff', async () => {
    api.llmSettings.mockResolvedValue({ enabled: true, has_api_key: true, model_name: 'claude-test' });
    const cfg = {
      steps: [{ id: 'sug-1', type: 'standard_scaler', columns: ['age'], params: { with_mean: false }, enabled: true }],
      algorithms: [{ id: 'lr', mode: 'auto', params: {} }],
    };
    api.suggest.mockResolvedValue({
      id: 'c-1',
      model_name: 'claude-test',
      error: null,
      response_json: {
        suggested_config_json: cfg,
        suggested_action: 'Scale age and train lr.',
        reasoning_summary: 'age is numeric.',
        risk_flags: ['dropped_column'],
      },
    });
    const user = userEvent.setup();
    renderPseudo(
      <Providers path="/">
        <PipelineAssistantPanel
          workspaceId="ws-1"
          pipelineSpecId="spec-1"
          steps={[{ id: 'old', type: 'text_tfidf', columns: [], params: {}, enabled: true }]}
          modelSelection={{ mode: 'single' }}
          catalogById={new Map(CATALOG.map((c) => [c.id, c]))}
          models={[{ id: 'lr', name: 'Logistic Regression' }]}
          onApply={() => {}}
        />
      </Providers>,
    );
    expect(await screen.findByText(pseudo('Get suggested transform steps and algorithms for this dataset. You review the changes as a diff before anything is applied.'))).toBeInTheDocument();
    expectNoRawLiterals();
    await user.click(screen.getByRole('button', { name: pseudo('Suggest a pipeline') }));
    expect(await screen.findByText('age is numeric.')).toBeInTheDocument();
    expect(screen.getAllByLabelText(pseudo('Added')).length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: pseudo('Reject') }));
    expect(screen.getByText(pseudo('Suggestion rejected. Nothing was changed.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: [...DATA, 'claude-test', 'age is numeric.', 'Scale age and train lr.', 'dropped_column', 'lr', 'with_mean=false'],
    });
  });

  it('run status strip', async () => {
    renderPseudo(
      <Providers path="/">
        <PipelineStudioRunStatus runId="run-0001-aaaa" />
      </Providers>,
    );
    expect(await screen.findByText(pseudo('running'))).toBeInTheDocument();
    expect(screen.getByText(pseudo('Open full run →'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['run-0001'] });
  });

  it('fitted pipeline diagram', async () => {
    const tree: PipelineNode = {
      type: 'pipeline',
      name: 'pipeline',
      class: 'Pipeline',
      module: 'sklearn.pipeline',
      params: {},
      is_root: true,
      children: [
        {
          type: 'column_transformer',
          name: 'prep',
          class: 'ColumnTransformer',
          module: 'sklearn.compose',
          params: {},
          branches: [
            { name: 'num', columns: ['a', 'b', 'c', 'd', 'e'], transformer: { type: 'leaf', name: 'imp', class: 'SimpleImputer', module: 'sklearn.impute._base', params: { strategy: 'mean' } } },
            { name: 'rest', columns: ['f'], transformer: { type: 'passthrough', name: 'pass', class: 'passthrough', module: '', params: {} } },
          ],
        },
        { type: 'leaf', name: 'model', class: 'LogisticRegression', module: 'sklearn.linear_model', params: { C: 1 }, is_estimator: true },
      ],
    };
    const user = userEvent.setup();
    renderPseudo(<PipelineDiagram tree={tree} />);
    expect(screen.getByText(pseudo('2 branches'))).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: pseudo('+1 more') }));
    expect(screen.getByText(pseudo('Imputer'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: [
        'ColumnTransformer', 'prep', 'num', 'rest', 'a', 'b', 'c', 'd', 'e', 'f', 'imp', 'SimpleImputer',
        'sklearn.impute', 'pass', 'passthrough', 'model', 'LogisticRegression', 'Logistic Regression', 'sklearn.linear_model',
      ],
    });
  });

  it('fitted pipeline diagram: drop and remainder slots use plain names', () => {
    const leaf = (name: string, cls: string, type: 'leaf' | 'passthrough') =>
      ({ type, name, class: cls, module: '', params: {} }) as PipelineNode;
    const tree = {
      type: 'column_transformer',
      name: 'ct',
      class: 'ColumnTransformer',
      module: 'sklearn.compose',
      params: {},
      is_root: true,
      branches: [
        { name: 'gone', columns: ['id_cliente'], transformer: leaf('gone', 'drop', 'passthrough') },
        { name: 'remainder', remainder: true, columns: ['plan'], transformer: leaf('remainder', 'FunctionTransformer', 'leaf') },
      ],
    } as unknown as PipelineNode;
    renderPseudo(<PipelineDiagram tree={tree} />);
    expect(screen.getByText(pseudo('Drop columns'))).toBeInTheDocument();
    expect(screen.getByText(pseudo('Other columns, unchanged'))).toBeInTheDocument();
    expect(screen.getByText('plan')).toBeInTheDocument();
    expect(screen.queryByText('Function Transformer')).not.toBeInTheDocument();
    expect(screen.queryByText('drop')).not.toBeInTheDocument();
  });

  it('fitted pipeline diagram unavailable', () => {
    renderPseudo(<PipelineDiagram tree={null} />);
    expect(screen.getByText(pseudo('Pipeline diagram unavailable — the trial pickle could not be inspected.'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('step param inputs: list, empty columns, free-text column, optional enum', async () => {
    const base = { required: false, group: '', description: '', default: null };
    const user = userEvent.setup();
    renderPseudo(
      <div>
        <StepParamInput param={{ ...base, name: 'tokens', kind: 'list' } as never} value={['x']} onChange={() => {}} />
        <StepParamInput param={{ ...base, name: 'cols', kind: 'columns' } as never} value={[]} onChange={() => {}} />
        <StepParamInput param={{ ...base, name: 'col', kind: 'column' } as never} value={null} onChange={() => {}} />
        <StepParamInput param={{ ...base, name: 'how', kind: 'enum', choices: ['mean'] } as never} value={null} onChange={() => {}} />
      </div>,
    );
    expect(screen.getByText(pseudo('No columns available.'))).toBeInTheDocument();
    expect(screen.getByRole('button', { name: pseudo('Remove x') })).toBeInTheDocument();
    await user.type(screen.getByPlaceholderText(pseudo('type a value, press Enter')), 'y');
    expectNoRawLiterals(document.body, { allow: ['x', 'mean'] });
  });
});

describe('Spanish', () => {
  it('the Pipeline Studio list renders in Spanish', async () => {
    await act(() => setLanguage('es'));
    render(list());
    expect(await screen.findByRole('heading', { name: 'Aún no hay pipelines' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo' }));
    expect(screen.getByRole('menuitem', { name: 'Nuevo pipeline' })).toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: 'Asistente de entrenamiento rápido' })).toBeInTheDocument();
  });
});
