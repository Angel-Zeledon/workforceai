/**
 * No-raw-literal coverage for TrialDetail (group C, ns `runs`): every tab,
 * the promote and compare dialogs, and the tuned / blended sections.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const api = vi.hoisted(() => ({
  trial: vi.fn(),
  get: vi.fn(),
  trials: vi.fn(),
  trialPlot: vi.fn(),
  trialCv: vi.fn(),
  trialCohorts: vi.fn(),
  trialPredict: vi.fn(),
  models: vi.fn(),
  pipeline: vi.fn(),
  registry: vi.fn(),
  access: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    trial: api.trial,
    get: api.get,
    trials: api.trials,
    trialPlot: api.trialPlot,
    trialCv: api.trialCv,
    trialCohorts: api.trialCohorts,
    trialPredict: api.trialPredict,
    trialPatch: vi.fn(),
    trialPromote: vi.fn(),
    trialUnpromote: vi.fn(),
    trialDownload: vi.fn(),
    ensembleOptions: vi.fn().mockResolvedValue({ meta_learners: [] }),
  },
  describeApi: { models: api.models },
  experimentsApi: { get: vi.fn().mockResolvedValue({ name: 'Iris exp' }) },
  workspacesApi: { get: vi.fn().mockResolvedValue({ name: 'Acme' }) },
  projectsApi: { get: vi.fn().mockResolvedValue({ name: 'Flowers' }) },
  pipelinesApi: { get: api.pipeline },
  projectMembersApi: { access: api.access },
  plotsApi: { registry: api.registry },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));
// Owned by other groups.
vi.mock('@/components/PipelineDiagram', () => ({ PipelineDiagram: () => null }));
vi.mock('@/components/deploy/DeployExportPanel', () => ({ DeployExportPanel: () => null }));
vi.mock('@/components/DeployFromPipelineDialog', () => ({ DeployFromPipelineDialog: () => null }));

import { TrialDetail } from './TrialDetail';

class FakeResizeObserver {
  observe() {}
  disconnect() {}
}

const TRIAL = {
  id: 't2',
  run_id: 'r1',
  workspace_id: 'w1',
  model_id: 'rf',
  task: 'classification',
  rank: 2,
  is_best: false,
  is_baseline: false,
  kind: 'compare',
  parent_trial_ids: [],
  has_artifact: true,
  fitted_pipeline_id: 'p1',
  metrics: { Accuracy: 0.9, AUC: 0.95 },
  params: { max_depth: 4, criterion: 'gini' },
  pipeline_steps: [
    { index: 0, name: 'scaler', class: 'StandardScaler', module: 'sklearn.preprocessing._data', params: { with_mean: true }, is_estimator: false },
    { index: 1, name: 'model', class: 'RandomForestClassifier', module: 'sklearn.ensemble._forest', params: {}, is_estimator: true },
  ],
  available_plots: ['confusion_matrix', 'feature_importance', 'mystery_plot'],
  pipeline_tree: null,
  run_snapshot: { task: 'classification', target: 'species', fold: 5, session_id: 42 },
  notes: 'Looks solid.',
  input_schema: {
    columns: [{ name: 'sepal_length', dtype: 'float64' }],
    sample_row: { sepal_length: 5.1 },
    target: 'species',
  },
  size_bytes: 2048,
  sha256: 'abc123',
  stored_path: '/data/rf.pkl',
  created_at: '2026-11-01T10:00:00Z',
};

const DATA = [
  'rf', 'Random Forest', 'Accuracy', 'AUC', 'Acme', 'Flowers', 'Iris exp', 'Looks solid.',
  'classification', 'species', '5', '42', 'max_depth', '4', 'criterion', 'gini', 'scaler',
  'StandardScaler', 'model', 'RandomForestClassifier', 'Random Forest Classifier', 'sklearn.preprocessing', 'sklearn.ensemble',
  'with_mean', 'true', 'iris-rf', 'lr', 'knn', 'mystery_plot', 'sepal_length', 'float64',
  'setosa', 'abc123', '/data/rf.pkl', 'petal_width', 'low', 'high', '★', 'Accuracy★',
  // Breadcrumb ids shown until the workspace / project / experiment names load.
  'w1', 'p', 'e',
  // Shared byte formatter.
  /[\d.,]+ (B|KB|MB)/,
  // The predict textarea holds user-editable JSON rows.
  /\[[\s\S]*/,
  /[+\-−]?[\d.,]+%?/, /\(?[+\-−]?[\d.,]+%\)/, /[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M/,
];

function renderAt(trial: Record<string, unknown> = TRIAL) {
  api.trial.mockResolvedValue(trial);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/runs/r1/trials/t2']}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  }
  return renderPseudo(
    <Routes>
      <Route path="/runs/:runId/trials/:trialId" element={<TrialDetail />} />
    </Routes>,
    { wrapper: Wrapper },
  );
}

// TrialDetail renders a large DOM, and every `screen.getByRole` walks all of
// it, computing roles, accessible names and visibility (~200 ms per query on a
// quiet machine). With a dozen such queries and clicks in one test, a test
// took ~3 s alone and passed the 5 s timeout when other suites ran alongside.
// The role queries below are scoped to the tab list, or to the section that
// holds the tabs and the open tab's content (found by attribute, which is
// cheap); they assert the same roles and names. The tab tours are also split
// so each test does one tab's worth of work.
function tablist(): HTMLElement {
  const el = document.querySelector<HTMLElement>('[role="tablist"]');
  expect(el).not.toBeNull();
  return el as HTMLElement;
}
const tab = (name: string) =>
  within(tablist()).getByRole('tab', {
    name: new RegExp(`^${pseudo(name).replace(/[[\]().]/g, '\\$&')}`),
  });
const panel = () =>
  within(document.querySelector<HTMLElement>('[role="tabpanel"]') as HTMLElement);

/** Render, wait for the header, and open tab `name` (if given). */
async function openTab(name?: string, trial?: Record<string, unknown>) {
  const user = userEvent.setup();
  renderAt(trial);
  await screen.findByText(pseudo('This trial'));
  if (name) await user.click(tab(name));
  return user;
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', FakeResizeObserver);
  api.get.mockResolvedValue({
    id: 'r1',
    status: 'succeeded',
    workspace_id: 'w1',
    project_id: 'p',
    experiment_id: 'e',
    snapshot: { task: 'classification' },
  });
  api.models.mockResolvedValue([{ id: 'rf', name: 'Random Forest' }]);
  api.access.mockResolvedValue({ role: 'editor', can_edit: true, can_manage: false });
  api.trials.mockResolvedValue({
    run_id: 'r1',
    items: [
      { id: 't1', model_id: 'lr', rank: 1, is_best: true, metrics: { Accuracy: 0.95, AUC: 0.97 } },
      { id: 't2', model_id: 'rf', rank: 2, is_best: false, metrics: { Accuracy: 0.9, AUC: 0.95 } },
      { id: 't3', model_id: 'knn', rank: null, is_best: false, is_baseline: true, metrics: {} },
    ],
  });
  api.pipeline.mockResolvedValue({ id: 'p1', name: 'iris-rf', version: 3, registered_model_id: 'm1' });
  api.trialPlot.mockResolvedValue({ figure: { data: [], layout: {} } });
  api.trialCv.mockResolvedValue({
    scoring: ['Accuracy'],
    rows: [{ fold: 1, Accuracy: 0.9 }],
    summary: { Accuracy: { mean: 0.9, std: 0.01 } },
  });
  api.trialCohorts.mockImplementation((_r: string, _t: string, column: string) =>
    Promise.resolve(
      column
        ? { available_columns: ['petal_width'], rows: [{ value: 'low', n: 10, metrics: { Accuracy: 0.8 } }] }
        : { available_columns: ['petal_width'], rows: [] },
    ),
  );
  api.trialPredict.mockResolvedValue({
    predictions: ['setosa'],
    probabilities: [[0.9, 0.1]],
    classes: ['setosa', 'other'],
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('no raw literals: trial detail', () => {
  it('header, KPI strip and overview (promotion, notes, context, vs best)', async () => {
    renderAt();
    await screen.findByText(pseudo('This trial'));
    await screen.findByText('iris-rf');
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('pipeline tab', async () => {
    const user = await openTab('Pipeline');
    await user.click(panel().getByRole('button', { name: new RegExp(pseudo('Standardize').replace(/[[\]().]/g, '\\$&')) }));
    await screen.findByText('with_mean');
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('hyperparameters tab', async () => {
    await openTab('Hyperparameters');
    await screen.findByText(pseudo('Parameter'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('plots tab', async () => {
    const user = await openTab('Plots');
    await screen.findByText(pseudo('Confusion matrix'));
    await user.click(panel().getByRole('button', { name: /Other/ }));
    expect(await screen.findAllByTestId('plotly-figure')).toHaveLength(1);
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('artifact tab', async () => {
    await openTab('Artifact');
    await screen.findByText(pseudo('Stored path'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('predict tab', async () => {
    const user = await openTab('Predict');
    await screen.findByText(pseudo('Input rows'));
    // The textarea holds user-editable JSON (data).
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(panel().getByRole('button', { name: pseudo('Run prediction') }));
    await screen.findByText(pseudo('Prediction'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('validation tab and cohort metrics', async () => {
    const user = await openTab('Validation');
    await screen.findByText(pseudo('mean ± std'));
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(panel().getByRole('button', { name: pseudo('Cohort metrics') }));
    await user.selectOptions(await panel().findByRole('combobox'), 'petal_width');
    await screen.findByText('low');
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('promote and compare dialogs', async () => {
    renderAt({ ...TRIAL, fitted_pipeline_id: null });
    await screen.findByText(pseudo('This trial'));
    await userEvent.click(screen.getByRole('button', { name: pseudo('Promote') }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText(pseudo('Description (optional)'));
    expectNoRawLiterals(document.body, { allow: DATA });
    await userEvent.click(within(dialog).getByRole('button', { name: pseudo('Cancel') }));
    await userEvent.click(screen.getByRole('button', { name: pseudo('Compare') }));
    await screen.findByText(pseudo('Compare with another trial'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('hides tune, ensemble and promote from project viewers', async () => {
    api.access.mockResolvedValue({ role: 'viewer', can_edit: false, can_manage: false });
    renderAt({ ...TRIAL, fitted_pipeline_id: null });
    await screen.findByText(pseudo('This trial'));
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: pseudo('Promote') })).not.toBeInTheDocument(),
    );
    expect(screen.queryByRole('button', { name: pseudo('Tune') })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: pseudo('Ensemble') })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: pseudo('Compare') })).toBeInTheDocument();
    expect(api.access).toHaveBeenCalledWith('p');
  });

  it('a tuned trial shows its tuning history', async () => {
    renderAt({
      ...TRIAL,
      kind: 'tuned',
      parent_trial_ids: ['t1'],
      params: {
        _tuning: { method: 'optuna', n_trials: 5, timeout: 60, trials_run: 3, stopped_by_timeout: true },
        _cv_history: {
          mean_test_score: [0.8, null, 0.9],
          std_test_score: [0.01, null, 0.02],
          params: [{}, {}, {}],
          state: ['complete', 'fail', 'complete'],
        },
        _best_params: { max_depth: 4 },
      },
    });
    await screen.findByText(pseudo('Tuning history'));
    await screen.findByText(pseudo('Tuned from'));
    expectNoRawLiterals(document.body, {
      allow: [...DATA, '_tuning', '_cv_history', '_best_params', /\{.*\}/, '…'],
    });
  });

  it('a blended trial shows its contribution chart', async () => {
    renderAt({ ...TRIAL, kind: 'blended', parent_trial_ids: ['t1', 't2'] });
    await screen.findByText(pseudo('Blend contribution'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('a blended regression trial that lowers the error beats its bases', async () => {
    api.trials.mockResolvedValue({
      run_id: 'r1',
      items: [
        { id: 't1', model_id: 'lr', rank: 2, is_best: false, metrics: { MAE: 2 } },
        { id: 't2', model_id: 'rf', rank: 3, is_best: false, metrics: { MAE: 3 } },
      ],
    });
    renderAt({
      ...TRIAL,
      kind: 'blended',
      task: 'regression',
      metrics: { MAE: 1 },
      parent_trial_ids: ['t1', 't2'],
      run_snapshot: { task: 'regression' },
    });
    await screen.findByText(pseudo('Blend contribution'));
    await screen.findByText(pseudo('Beat best base by 1.0000'));
    await screen.findByText(pseudo('Lower is better: the smallest bar wins.'));
  });
});
