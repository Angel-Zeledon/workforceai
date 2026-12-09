import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: vi.fn(),
    trials: vi.fn(),
    trialDownload: vi.fn(),
    ensembleOptions: vi.fn(),
    createEnsemble: vi.fn(),
  },
  experimentsApi: { get: vi.fn() },
  describeApi: { models: vi.fn(), metrics: vi.fn() },
  pipelineSpecsApi: { get: vi.fn() },
}));
// Plotly needs canvas / createObjectURL, which jsdom lacks; charts are not under test here.
vi.mock('react-plotly.js', () => ({ default: () => null }));
// Project editors only: picking models to combine is an editor action.
vi.mock('@/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ canEdit: true, canManage: true, loading: false, access: undefined }),
}));

vi.mock('@/api/downloads', async (original) => ({
  ...(await original<typeof import('@/api/downloads')>()),
  fetchFile: vi.fn(),
  saveBlob: vi.fn(),
}));

import { fetchFile, saveBlob } from '@/api/downloads';
import { describeApi, experimentsApi, pipelineSpecsApi, runsApi } from '@/api/endpoints';
import { useDownloads } from '@/state/downloads';
import { RunLeaderboard } from './RunResults';
import { useRunResults } from './useRunResults';

/** The run page's Leaderboard tab body (the page header has its own tests). */
function Leaderboard() {
  const { runId = '' } = useParams();
  return <RunLeaderboard data={useRunResults(runId)} />;
}

const trial = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1',
  model_id: id,
  name: id,
  rank: null,
  metrics: {},
  is_best: false,
  status: 'succeeded',
  started_at: null,
  finished_at: null,
  duration_ms: 1500,
  error: null,
  fitted_pipeline_id: null,
  has_artifact: true,
  size_bytes: 2048,
  kind: 'compare',
  parent_trial_ids: [],
  created_at: null,
  ...over,
});

const baseRun = {
  id: 'r1',
  experiment_id: 'e1',
  project_id: 'p1',
  workspace_id: 'w1',
  status: 'succeeded',
  started_at: null,
  finished_at: null,
  snapshot: { task: 'regression' },
  pipeline_spec_id: 'spec1',
};

function setRun(over: Record<string, unknown> = {}) {
  vi.mocked(runsApi.get).mockResolvedValue({ ...baseRun, ...over } as never);
}
function setTrials(items: unknown[]) {
  vi.mocked(runsApi.trials).mockResolvedValue({ run_id: 'r1', items } as never);
}
function setEnsembleOptions(over: Record<string, unknown> = {}) {
  vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
    supported: false,
    reason: null,
    task: 'regression',
    min_members: 2,
    max_members: 10,
    blend_methods: [],
    meta_learners: [],
    trials: [],
    ...over,
  } as never);
}

function renderPage(path = '/runs/r1') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/runs/:runId" element={<Leaderboard />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Model names in table body order. */
function rowNames(): string[] {
  const table = screen.getByRole('table');
  return within(table)
    .getAllByRole('row')
    .slice(1)
    .map((r) => within(r).queryAllByRole('cell')[1]?.textContent ?? '');
}

describe('<RunLeaderboard>', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setRun();
    setEnsembleOptions();
    vi.mocked(experimentsApi.get).mockResolvedValue({
      name: 'House prices',
      task: 'regression',
      target: 'price',
    } as never);
    vi.mocked(describeApi.models).mockResolvedValue([]);
    vi.mocked(describeApi.metrics).mockResolvedValue([]);
    vi.mocked(pipelineSpecsApi.get).mockResolvedValue({
      model_selection: { mode: 'compare' },
    } as never);
  });

  it('highlights the lowest RMSE and shows the failed-trial error on expand', async () => {
    vi.mocked(pipelineSpecsApi.get).mockResolvedValue({
      model_selection: { mode: 'compare', sort: 'rmse' },
    } as never);
    setTrials([
      trial('ridge', { metrics: { RMSE: 3.2 } }),
      trial('lasso', { metrics: { RMSE: 1.1 } }),
      trial('broken', {
        status: 'failed',
        error: 'ValueError: boom',
        has_artifact: false,
        size_bytes: null,
        duration_ms: null,
      }),
    ]);
    renderPage();
    expect(await screen.findByText('Best model')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('lasso');
    // The winner's card and its row.
    expect(screen.getAllByRole('button', { name: 'Download lasso' })).toHaveLength(2);
    expect(screen.getByRole('img', { name: 'Best model' })).toBeInTheDocument();
    expect(screen.queryByText(/boom/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /show error/i }));
    expect(screen.getByText(/ValueError: boom/)).toBeInTheDocument();
  });

  it('never picks a baseline trial as the best model', async () => {
    setTrials([
      trial('dummy', { metrics: { R2: 0.99 }, is_baseline: true }),
      trial('real', { metrics: { R2: 0.6 } }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('real');
    // The export panel does not offer the baseline either.
    expect(screen.queryByLabelText('Model to export')).not.toBeInTheDocument();
  });

  it('regression: R2 beats a leading MAE key when nothing else says otherwise', async () => {
    setTrials([
      trial('a', { metrics: { MAE: 1, R2: 0.5 } }),
      trial('b', { metrics: { MAE: 9, R2: 0.9 } }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('b');
    expect(screen.getByText(/ranked by R2/)).toBeInTheDocument();
    expect(rowNames()[0]).toContain('b');
  });

  it('classification: AUC descending by default (audit H5), Accuracy when there is no AUC', async () => {
    setRun({ snapshot: { task: 'classification' } });
    setTrials([
      trial('ranks', { metrics: { AUC: 0.99, Accuracy: 0.7 } }),
      trial('majority', { metrics: { AUC: 0.5, Accuracy: 0.95 } }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('ranks');
    expect(rowNames()[0]).toContain('ranks');
  });

  it('classification with a rare class ranks by PR-AUC and says why', async () => {
    setRun({ snapshot: { task: 'classification' } });
    setTrials([
      trial('auc', { metrics: { 'PR-AUC': 0.2, AUC: 0.95, Accuracy: 0.97 } }),
      trial('pure', { metrics: { 'PR-AUC': 0.6, AUC: 0.9, Accuracy: 0.96 } }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('pure');
    expect(screen.getByText(/Ranked by PR-AUC: the class the models look for is under 10%/)).toBeInTheDocument();
  });

  it('classification without AUC falls back to Accuracy', async () => {
    setRun({ snapshot: { task: 'classification' } });
    setTrials([
      trial('low', { metrics: { Accuracy: 0.7 } }),
      trial('high', { metrics: { Accuracy: 0.95 } }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('high');
  });

  it('prefers the server rank over the engine default', async () => {
    setTrials([
      trial('a', { metrics: { R2: 0.9 }, rank: 2 }),
      trial('b', { metrics: { R2: 0.1 }, rank: 1 }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('b');
  });

  it('click sorts best-first then reverses; null time sorts last both ways', async () => {
    setTrials([
      trial('slow', { metrics: { R2: 0.5 }, duration_ms: 90_000 }),
      trial('fast', { metrics: { R2: 0.7 }, duration_ms: 500 }),
      trial('unknown', { metrics: { R2: 0.6 }, duration_ms: null }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    // Header buttons: R2, Training time, Size.
    await userEvent.click(screen.getByRole('button', { name: /^R2/ }));
    expect(rowNames().map((n) => n.trim())).toEqual(['fast', 'unknown', 'slow']);
    await userEvent.click(screen.getByRole('button', { name: /^R2/ }));
    expect(rowNames().map((n) => n.trim())).toEqual(['slow', 'unknown', 'fast']);

    await userEvent.click(screen.getByRole('button', { name: /^training time/i }));
    expect(rowNames().map((n) => n.trim())).toEqual(['fast', 'slow', 'unknown']);
    await userEvent.click(screen.getByRole('button', { name: /^training time/i }));
    expect(rowNames().map((n) => n.trim())).toEqual(['slow', 'fast', 'unknown']);
  });

  it('formats time and size per row, with placeholders for missing values', async () => {
    setTrials([
      trial('a', { metrics: { R2: 0.9 }, duration_ms: 1500, size_bytes: 2048 }),
      trial('b', { metrics: { R2: 0.5 }, duration_ms: 125_000, size_bytes: null }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    const [rowA, rowB] = within(screen.getByRole('table'))
      .getAllByRole('row')
      .slice(1);
    expect(within(rowA).getByText('1.5 s')).toBeInTheDocument();
    expect(within(rowA).getByText('2.00 KB')).toBeInTheDocument();
    expect(within(rowB).getByText('2m 05s')).toBeInTheDocument();
    expect(within(rowB).getByText('—')).toBeInTheDocument();
  });

  it('narrow screens: extra columns wait behind a toggle so none hide under Download', async () => {
    setTrials([trial('a', { metrics: { R2: 0.9, MAE: 1, MSE: 2, RMSE: 3, MAPE: 5 } })]);
    renderPage();
    await screen.findByText('Best model');
    const table = screen.getByRole('table');
    // Columns: pick, model, then the metrics; the 4th metric (index 5) is an extra.
    const header = (i: number) => within(table).getAllByRole('columnheader')[i];
    expect(header(4)).not.toHaveClass('hidden');
    expect(header(5)).toHaveClass('hidden', '2xl:table-cell');
    const toggle = screen.getByRole('button', { name: 'Show all columns' });
    await userEvent.click(toggle);
    expect(header(5)).not.toHaveClass('hidden');
    expect(screen.getByRole('button', { name: 'Show fewer columns' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('shows +N more when the best model has more metrics than displayed', async () => {
    setTrials([
      trial('a', {
        metrics: { R2: 0.9, MAE: 1, MSE: 2, RMSE: 3, RMSLE: 4, MAPE: 5, X: 6 },
      }),
    ]);
    renderPage();
    await screen.findByText('Best model');
    expect(screen.getByText('More')).toBeInTheDocument();
    expect(screen.getByText('+2')).toBeInTheDocument();
  });

  it('shows a loading state while the trials load', async () => {
    vi.mocked(runsApi.trials).mockReturnValue(new Promise(() => {}) as never);
    renderPage();
    expect(await screen.findByText(/loading results/i)).toBeInTheDocument();
  });

  it('shows an error state with retry when trials fail to load', async () => {
    vi.mocked(runsApi.trials).mockRejectedValueOnce(new Error('boom'));
    renderPage();
    expect(await screen.findByText(/could not load the trained models/i)).toBeInTheDocument();
    expect(screen.queryByText(/no model finished successfully/i)).not.toBeInTheDocument();
    setTrials([trial('a', { metrics: { R2: 0.9 } })]);
    await userEvent.click(screen.getByRole('button', { name: /retry/i }));
    expect(await screen.findByText('Best model')).toBeInTheDocument();
  });

  it('shows an empty state when no models were trained', async () => {
    setTrials([]);
    renderPage();
    expect(await screen.findByText(/no models were trained/i)).toBeInTheDocument();
    expect(screen.getByText(/no model finished successfully/i)).toBeInTheDocument();
  });

  it('when every model failed, groups the reasons and offers Edit pipeline', async () => {
    setRun({ status: 'failed' });
    setTrials([
      trial('a', { status: 'failed', has_artifact: false, error: 'bad column' }),
      trial('b', { status: 'failed', has_artifact: false, error: 'bad column' }),
      trial('c', { status: 'failed', has_artifact: false, error: 'out of memory' }),
    ]);
    renderPage();
    expect(await screen.findByText(/why they failed/i)).toBeInTheDocument();
    expect(screen.getByText(/bad column/)).toBeInTheDocument();
    expect(screen.getByText(/2 models failed for this reason/i)).toBeInTheDocument();
  });
});

describe('<RunLeaderboard> ensembles', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setRun({ snapshot: { task: 'classification' } });
    vi.mocked(experimentsApi.get).mockResolvedValue({
      name: 'Iris',
      task: 'classification',
      target: 'species',
    } as never);
    vi.mocked(describeApi.models).mockResolvedValue([]);
    vi.mocked(describeApi.metrics).mockResolvedValue([]);
    vi.mocked(pipelineSpecsApi.get).mockResolvedValue({
      model_selection: { mode: 'compare' },
    } as never);
    setTrials([
      trial('lr', { metrics: { Accuracy: 0.95 } }),
      trial('ridge', { metrics: { Accuracy: 0.9 } }),
      trial('nb', { metrics: { Accuracy: 0.8 } }),
      trial('broken', { status: 'failed', has_artifact: false, error: 'x' }),
    ]);
    setEnsembleOptions({
      supported: true,
      task: 'classification',
      blend_methods: [
        { id: 'soft', label: 'Soft voting', description: 'Averages probabilities.' },
        { id: 'hard', label: 'Hard voting', description: 'Majority vote.' },
      ],
      meta_learners: [
        { id: 'lr', name: 'Logistic Regression' },
        { id: 'rf', name: 'Random Forest' },
      ],
      trials: [
        { id: 'lr', eligible: true, reason: null, supports_proba: true },
        { id: 'ridge', eligible: true, reason: null, supports_proba: false },
        { id: 'nb', eligible: true, reason: null, supports_proba: true },
        {
          id: 'broken',
          eligible: false,
          reason: 'Only models that trained successfully can be combined.',
          supports_proba: true,
        },
      ],
    });
  });

  const box = (name: string) =>
    screen.getByRole('checkbox', { name: `Select ${name}` });
  const bar = () => screen.queryByRole('region', { name: /ensemble actions/i });

  it('selects rows (keyboard too) and shows the action bar from two models', async () => {
    renderPage();
    await screen.findByText(/2 to 10 to blend or stack/i);
    expect(box('broken')).toBeDisabled();
    expect(box('broken').parentElement).toHaveAttribute(
      'title',
      'Only models that trained successfully can be combined.',
    );
    // The reason is also exposed to assistive tech (disabled boxes can't be focused).
    expect(box('broken')).toHaveAccessibleDescription(
      'Only models that trained successfully can be combined.',
    );

    await userEvent.click(box('lr'));
    expect(box('lr')).toHaveAttribute('aria-checked', 'true');
    // One model: it can be downloaded, not combined.
    expect(bar()).toHaveTextContent('1 model selected');
    expect(within(bar()!).getByRole('button', { name: /^combine/i })).toBeDisabled();

    box('nb').focus();
    await userEvent.keyboard(' ');
    expect(box('nb')).toHaveAttribute('aria-checked', 'true');
    expect(bar()).toHaveTextContent('2 models selected');

    await userEvent.click(within(bar()!).getByRole('button', { name: /clear/i }));
    expect(bar()).not.toBeInTheDocument();
  });

  it('blend: soft voting is disabled with a reason when a member lacks probabilities', async () => {
    vi.mocked(runsApi.createEnsemble).mockResolvedValue({ id: 'new' } as never);
    renderPage();
    await screen.findByText(/2 to 10 to blend or stack/i);
    await userEvent.click(box('lr'));
    await userEvent.click(box('ridge'));
    await userEvent.click(within(bar()!).getByRole('button', { name: /^combine/i }));
    await userEvent.click(within(screen.getByRole('dialog', { name: /combine models/i })).getByRole('button', { name: /blend models/i }));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('radio', { name: /soft voting/i })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    expect(within(dialog).getByRole('radio', { name: /hard voting/i })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(within(dialog).getByText(/ridge doesn't provide/i)).toBeInTheDocument();

    const callsBefore = vi.mocked(runsApi.trials).mock.calls.length;
    const optionCallsBefore = vi.mocked(runsApi.ensembleOptions).mock.calls.length;
    await userEvent.click(within(dialog).getByRole('button', { name: /start blend/i }));
    expect(runsApi.createEnsemble).toHaveBeenCalledWith('r1', {
      kind: 'blend',
      trial_ids: ['lr', 'ridge'],
      method: 'hard',
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(vi.mocked(runsApi.trials).mock.calls.length).toBeGreaterThan(callsBefore);
    // Options are refreshed too, so the new ensemble row gets its eligibility.
    expect(vi.mocked(runsApi.ensembleOptions).mock.calls.length).toBeGreaterThan(
      optionCallsBefore,
    );
    expect(bar()).not.toBeInTheDocument();
  });

  it('stack: sends the chosen meta-learner and surfaces server errors', async () => {
    vi.mocked(runsApi.createEnsemble).mockRejectedValue(
      new Error('An ensemble can combine at most 10 models.'),
    );
    renderPage();
    await screen.findByText(/2 to 10 to blend or stack/i);
    await userEvent.click(box('lr'));
    await userEvent.click(box('nb'));
    await userEvent.click(within(bar()!).getByRole('button', { name: /^combine/i }));
    await userEvent.click(within(screen.getByRole('dialog', { name: /combine models/i })).getByRole('button', { name: /stack models/i }));

    const dialog = await screen.findByRole('dialog');
    await userEvent.selectOptions(within(dialog).getByLabelText('Meta-learner'), 'rf');
    await userEvent.click(within(dialog).getByRole('button', { name: /start stack/i }));
    expect(runsApi.createEnsemble).toHaveBeenCalledWith('r1', {
      kind: 'stack',
      trial_ids: ['lr', 'nb'],
      meta_learner: 'rf',
    });
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'An ensemble can combine at most 10 models.',
    );
  });

  it('hides the selection hint when fewer than two models are eligible', async () => {
    setTrials([
      trial('lr', { metrics: { Accuracy: 0.95 } }),
      trial('broken', { status: 'failed', has_artifact: false, error: 'x' }),
    ]);
    setEnsembleOptions({
      supported: true,
      task: 'classification',
      trials: [
        { id: 'lr', eligible: true, reason: null, supports_proba: true },
        { id: 'broken', eligible: false, reason: 'Failed.', supports_proba: true },
      ],
    });
    renderPage();
    await screen.findByText('Best model');
    expect(await screen.findAllByRole('checkbox')).toHaveLength(2);
    expect(screen.queryByText(/2 to 10 to blend or stack/i)).not.toBeInTheDocument();
  });

  it('explains why ensembles are unavailable; models can still be picked to download', async () => {
    setEnsembleOptions({
      supported: false,
      reason: 'Blend and stack are only available for classification and regression.',
    });
    renderPage();
    expect(await screen.findByText(/only available for classification/)).toBeInTheDocument();
    await userEvent.click(box('lr'));
    expect(within(bar()!).queryByRole('button', { name: /^combine/i })).not.toBeInTheDocument();
    expect(within(bar()!).getByRole('button', { name: 'Download selected (1)' })).toBeEnabled();
  });

  it('a model that cannot be combined can be picked; Combine says why it is off', async () => {
    setEnsembleOptions({
      supported: true,
      task: 'classification',
      trials: [
        { id: 'lr', eligible: true, reason: null, supports_proba: true },
        { id: 'ridge', eligible: true, reason: null, supports_proba: true },
        { id: 'nb', eligible: false, reason: 'No.', supports_proba: true },
      ],
    });
    renderPage();
    await screen.findByText(/to 10 to blend or stack/i);
    await userEvent.click(box('lr'));
    await userEvent.click(box('nb'));
    const combine = within(bar()!).getByRole('button', { name: /^combine/i });
    expect(combine).toBeDisabled();
    expect(combine).toHaveAccessibleDescription('Some of the picked models cannot be combined.');
  });
});

describe('<RunLeaderboard> downloads', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useDownloads.setState({ items: [] });
    vi.mocked(fetchFile).mockResolvedValue({ blob: new Blob(['x']) });
    setRun({ id: 'r1', snapshot: { task: 'classification' } });
    setEnsembleOptions();
    vi.mocked(experimentsApi.get).mockResolvedValue({ name: 'pipeline-studio:Iris', task: 'classification', target: 'y' } as never);
    vi.mocked(describeApi.models).mockResolvedValue([]);
    vi.mocked(describeApi.metrics).mockResolvedValue([]);
    vi.mocked(pipelineSpecsApi.get).mockResolvedValue({ model_selection: { mode: 'compare' } } as never);
    setTrials([
      trial('lr', { metrics: { Accuracy: 0.95 } }),
      trial('nb', { metrics: { Accuracy: 0.8 } }),
      trial('broken', { status: 'failed', has_artifact: false, error: 'x' }),
      trial('old', { has_artifact: false, size_bytes: null, metrics: { Accuracy: 0.1 } }),
    ]);
  });

  it('downloads a model that did not win with one click, named by model and run', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Download nb' }));
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), 'nb_run-r1.pkl'));
    expect(vi.mocked(fetchFile).mock.calls[0]![0]).toBe('/runs/r1/trials/nb/download');
  });

  it('offers the other formats and marks the ones the server cannot make', async () => {
    vi.mocked(fetchFile).mockRejectedValueOnce(
      Object.assign(new Error('no onnx'), { response: { status: 422, data: { detail: 'no onnx' } } }),
    );
    renderPage();
    const menu = await screen.findByRole('button', { name: 'Formats to download nb' });
    await userEvent.click(menu);
    await userEvent.click(screen.getByRole('menuitem', { name: /^ONNX/ }));
    await waitFor(() => expect(useDownloads.getState().items[0]?.status).toBe('error'));
    expect(vi.mocked(fetchFile).mock.calls[0]![0]).toBe('/runs/r1/trials/nb/export/onnx');
    await userEvent.click(menu);
    expect(screen.getByRole('menuitem', { name: /^ONNX/ })).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(screen.getByRole('menuitem', { name: /^Docker/ }));
    await waitFor(() =>
      expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), 'nb_run-r1_docker_kit.zip'),
    );
  });

  it('says why a model has no file', async () => {
    renderPage();
    const failed = await screen.findByRole('button', { name: 'Download broken' });
    expect(failed).toBeDisabled();
    expect(failed).toHaveAccessibleDescription(/training failed/i);
    expect(screen.getByRole('button', { name: 'Download old' })).toHaveAccessibleDescription(/not stored/i);
  });

  it('downloads every model, or only the picked ones, as one zip', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Download all models (2)' }));
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), 'Iris_run-r1_models.zip'));
    expect(vi.mocked(fetchFile).mock.calls[0]![0]).toBe('/runs/r1/models/download');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select nb' }));
    await userEvent.click(screen.getByRole('button', { name: 'Download selected (1)' }));
    await waitFor(() => expect(fetchFile).toHaveBeenCalledTimes(2));
    expect(vi.mocked(fetchFile).mock.calls[1]![0]).toBe('/runs/r1/models/download?trial_id=nb');
  });

  it('keeps sort, picks and page in the URL', async () => {
    renderPage('/runs/r1?sort=Accuracy&pick=nb');
    await screen.findByText('Best model');
    expect(rowNames()[0]).toContain('old');
    expect(screen.getByRole('checkbox', { name: 'Select nb' })).toHaveAttribute('aria-checked', 'true');
  });

  it('explains a failed run and links how it was trained', async () => {
    setRun({ status: 'failed', error: 'ValueError: boom', snapshot: { task: 'classification' } });
    renderPage();
    const note = await screen.findByTestId('run-state-notice');
    expect(note).toHaveTextContent('This run failed');
    expect(note).toHaveTextContent('ValueError: boom');
    expect(within(note).getByRole('link', { name: /how it was trained/i })).toHaveAttribute('href', '/runs/r1?tab=log');
  });
});
