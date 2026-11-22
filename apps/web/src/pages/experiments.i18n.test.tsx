/**
 * No-raw-literal coverage for the experiment setup screens (namespace
 * `experiments`): /experiments/new, the experiment detail page, the AI
 * designer modal, the trials card and the configuration form.
 */
import { describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { NewExperiment } from '@/pages/NewExperiment';
import { ExperimentDetail } from '@/pages/ExperimentDetail';
import { ExperimentDesignerModal } from '@/components/ExperimentDesignerModal';
import { ExperimentTrialsCard } from '@/components/ExperimentTrialsCard';
import { ExperimentConfigForm } from '@/components/ExperimentConfigForm';
import { Stepper } from '@/components/Stepper';
import type { SetupParamSchema } from '@/api/types';
import { setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const mocks = vi.hoisted(() => ({
  dataSources: vi.fn(),
  profile: vi.fn(),
  templates: vi.fn(),
  setupParams: vi.fn(),
  design: vi.fn(),
  trials: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'Acme WS' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p-1', name: 'Churn project' }) },
  dataSourcesApi: { list: mocks.dataSources, profile: mocks.profile },
  templatesApi: { list: mocks.templates },
  describeApi: {
    setupParams: mocks.setupParams,
    models: () => Promise.resolve([]),
  },
  experimentsApi: {
    get: () =>
      Promise.resolve({
        id: 'e-1',
        name: 'baseline-exp',
        task: 'classification',
        target: 'churn',
        setup_params: { normalize: true, fold: 5 },
      }),
  },
  runsApi: {
    listForExperiment: () =>
      Promise.resolve([
        {
          id: 'r-1',
          status: 'succeeded',
          duration_ms: 12_000,
          created_at: '2026-11-10T10:00:00Z',
          snapshot: { plan: 'compare', data_source_id: 'ds-1' },
        },
      ]),
  },
  llmApi: { designExperiment: mocks.design },
  trialsApi: { forExperiment: mocks.trials },
}));
// Owned by other groups: covered by their own no-literal tests.
vi.mock('@/components/BackButton', () => ({ BackButton: () => null }));
vi.mock('@/components/ColumnPickerModal', () => ({ ColumnPickerModal: () => null }));
vi.mock('@/components/PlanLimitNotice', () => ({ PlanLimitNotice: () => null }));

const CSV = {
  id: 'ds-1',
  workspace_id: 'ws-1',
  name: 'churn.csv',
  kind: 'csv_upload',
  description: null,
  config: { rows: 1200, columns: ['age', 'churn'] },
  created_at: '2026-11-01T00:00:00Z',
  created_by: 'u',
};

const SCHEMA: SetupParamSchema = {
  task: 'classification',
  groups: ['general'],
  parameters: [
    { name: 'train_size', kind: 'float', default: 0.7, description: 'Proportion of rows used for training.', choices: null, minimum: 0.1, maximum: 0.95, required: false, group: 'general' },
    { name: 'fold', kind: 'int', default: 10, description: 'Number of cross-validation folds.', choices: null, minimum: 2, maximum: 20, required: false, group: 'general' },
    { name: 'fold_strategy', kind: 'choice', default: 'stratifiedkfold', description: 'Cross-validation splitter.', choices: ['kfold', 'stratifiedkfold', 'groupkfold', 'timeseries'], minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'session_id', kind: 'int', default: null, description: 'Seed for reproducibility.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'use_gpu', kind: 'bool', default: false, description: 'Train on the GPU when available.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'custom_flag', kind: 'bool', default: false, description: 'A future engine flag.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'custom_text', kind: 'str', default: 'x', description: 'A future engine string.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
  ],
} as unknown as SetupParamSchema;

function wrapper(path: string, route: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={route} element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

function plain({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
}

const NEW_PATH = '/workspaces/ws-1/projects/p-1/experiments/new';
const NEW_ROUTE = '/workspaces/:wsId/projects/:projectId/experiments/new';
const DETAIL_PATH = '/workspaces/ws-1/projects/p-1/experiments/e-1';
const DETAIL_ROUTE = '/workspaces/:wsId/projects/:projectId/experiments/:experimentId';

/** API data rendered verbatim on these screens. */
const DATA = [
  'Acme WS',
  'Churn project',
  'churn.csv',
  'age',
  'churn',
  'Baseline template',
  'baseline-exp',
  'compare',
  'churn is categorical.',
];

function setupNewExperiment(opts: { csvs?: unknown[]; suggestion?: unknown } = {}) {
  mocks.dataSources.mockResolvedValue(opts.csvs ?? [CSV]);
  mocks.profile.mockResolvedValue({ suggested_task: opts.suggestion ?? null });
  mocks.templates.mockResolvedValue({ items: [{ id: 'tpl-1', name: 'Baseline template', setup_params: {} }] });
  mocks.setupParams.mockResolvedValue({ task: 'classification', parameters: [], groups: [] });
}

describe('no raw literals', () => {
  it('new experiment: loaded with a dataset, a template and a suggestion', async () => {
    setupNewExperiment({ suggestion: { task: 'regression', target: 'churn', reason: 'churn is categorical.' } });
    renderPseudo(<NewExperiment />, { wrapper: wrapper(NEW_PATH, NEW_ROUTE) });
    await screen.findByText(pseudo('Start from template'));
    await screen.findByText('churn.csv');
    await waitFor(() => expect(screen.getByTestId('task-suggestion')).toHaveTextContent('churn is categorical.'));
    expect(screen.getByRole('heading', { name: pseudo('Quick train wizard') })).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('new experiment: ready-to-launch summary and a different-task suggestion', async () => {
    setupNewExperiment({ suggestion: { task: 'regression', target: 'churn', reason: 'churn is categorical.' } });
    renderPseudo(<NewExperiment />, { wrapper: wrapper(NEW_PATH, NEW_ROUTE) });
    await screen.findByText('churn.csv');
    await waitFor(() => expect(screen.getByTestId('task-suggestion')).toHaveTextContent('churn is categorical.'));
    await userEvent.click(screen.getByRole('button', { name: new RegExp(pseudo('Clustering')) }));
    await userEvent.type(screen.getByLabelText(new RegExp(pseudo('Experiment name'))), 'my-exp');
    await screen.findByText(/Will create "my-exp"/);
    expect(screen.getByTestId('task-suggestion')).toHaveTextContent('you chose a different task');
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('new experiment: no data sources and no task suggested', async () => {
    setupNewExperiment({ csvs: [], suggestion: { task: null, target: null, reason: 'churn is categorical.' } });
    renderPseudo(<NewExperiment />, { wrapper: wrapper(NEW_PATH, NEW_ROUTE) });
    await screen.findByText(pseudo('No data sources in this workspace yet'));
    expect(screen.getByText(pseudo('Give the experiment a name to continue.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('experiment detail: runs and setup tabs', async () => {
    mocks.dataSources.mockResolvedValue([CSV]);
    renderPseudo(<ExperimentDetail />, { wrapper: wrapper(DETAIL_PATH, DETAIL_ROUTE) });
    await screen.findByRole('heading', { name: 'baseline-exp' });
    await screen.findByText('churn.csv');
    expect(screen.getByText(pseudo('succeeded'))).toBeInTheDocument();
    const allow = [...DATA, /^Nov \d+, 2026, .+$/, /^[\d.,]+ s$/];
    expectNoRawLiterals(document.body, { allow });

    await userEvent.click(screen.getByRole('tab', { name: new RegExp(pseudo('Setup parameters')) }));
    await screen.findByText('normalize');
    expectNoRawLiterals(document.body, { allow });
  });

  it('designer modal: form, then the advice', async () => {
    mocks.dataSources.mockResolvedValue([CSV]);
    mocks.design.mockResolvedValue({
      provider: 'anthropic',
      model_name: 'claude-x',
      latency_ms: 1234,
      response_json: {
        suggested_action: 'Compare tree ensembles.',
        reasoning_summary: 'The target is imbalanced.',
        risk_flags: ['class imbalance'],
        suggested_config_json: { task: 'classification' },
      },
    });
    renderPseudo(<ExperimentDesignerModal workspaceId="ws-1" open onClose={() => {}} />, { wrapper: plain });
    await screen.findByRole('option', { name: 'churn.csv' });
    expectNoRawLiterals(document.body, { allow: DATA });

    await userEvent.selectOptions(screen.getByLabelText(new RegExp(pseudo('Dataset'))), 'ds-1');
    await userEvent.type(screen.getByLabelText(new RegExp(pseudo('Goal'))), 'predict churn');
    await userEvent.click(screen.getByRole('button', { name: pseudo('Design experiment') }));
    await screen.findByText('Compare tree ensembles.');
    expect(screen.getByText(pseudo('Suggested RunConfig'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: [...DATA, 'predict churn', 'Compare tree ensembles.', 'The target is imbalanced.', 'class imbalance'],
    });
  });

  it('designer modal: workspace without CSVs', async () => {
    mocks.dataSources.mockResolvedValue([]);
    renderPseudo(<ExperimentDesignerModal workspaceId="ws-1" open onClose={() => {}} />, { wrapper: plain });
    await screen.findByText(pseudo('No CSVs in this workspace yet. Upload one from the workspace home page, then come back.'));
    expectNoRawLiterals();
  });

  it('trials card: grouped trials, and the empty state', async () => {
    const base = { workspace_id: 'ws-1', experiment_id: 'e-1', rank: null, is_best: false, params: {}, started_at: null, finished_at: null, duration_ms: null, error: null, stored_path: null, sha256: null, size_bytes: null, has_artifact: false };
    mocks.trials.mockResolvedValue({
      items: [
        { ...base, id: 't-1', run_id: 'run-abcdef123', name: 'lr', model_id: 'lr', kind: 'compare', status: 'succeeded', metrics: { Accuracy: 0.91 }, created_at: '2026-11-01T00:00:00Z' },
        { ...base, id: 't-2', run_id: null, name: null, model_id: 'rf', kind: 'tuned', status: 'failed', metrics: {}, created_at: null },
      ],
    });
    const { unmount } = renderPseudo(<ExperimentTrialsCard experimentId="e-1" />, { wrapper: plain });
    await screen.findByText('lr');
    expect(screen.getByText(new RegExp(pseudo('Standalone')))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['lr', 'rf', 'Accuracy', /^.+ ago$|^last .+$/] });
    unmount();

    mocks.trials.mockResolvedValue({ items: [] });
    renderPseudo(<ExperimentTrialsCard experimentId="e-2" />, { wrapper: plain });
    await screen.findByText(pseudo('No trials yet'));
    expectNoRawLiterals();
  });

  it('configuration form, including the schema-driven fallback', () => {
    renderPseudo(
      <ExperimentConfigForm schema={SCHEMA} values={{ session_id: 7 }} onChange={() => {}} rowCount={1000} />,
    );
    expect(screen.getByText(pseudo('Other options'))).toBeInTheDocument();
    expect(screen.getByText(pseudo('Stratified'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: [
        ...SCHEMA.parameters.map((p) => p.description),
        'custom_flag',
        'custom_text',
        'timeseries',
      ],
    });
  });

  it('stepper', () => {
    renderPseudo(<Stepper current="algorithms" resultsHref="/runs/r-1" />, { wrapper: plain });
    expect(screen.getByText(pseudo('Algorithms'))).toBeInTheDocument();
    expectNoRawLiterals();
  });
});

describe('Spanish', () => {
  it('the new-experiment page renders in Spanish', async () => {
    setupNewExperiment();
    await act(() => setLanguage('es'));
    render(<NewExperiment />, { wrapper: wrapper(NEW_PATH, NEW_ROUTE) });
    expect(await screen.findByRole('heading', { name: 'Asistente de entrenamiento rápido' })).toBeInTheDocument();
    await screen.findByText('churn.csv');
    expect(screen.getByText(/1.?200 filas/)).toBeInTheDocument();
  });
});
