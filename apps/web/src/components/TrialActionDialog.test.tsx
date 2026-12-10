import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

vi.mock('@/api/endpoints', () => ({
  runsApi: { createEnsemble: vi.fn(), ensembleOptions: vi.fn() },
  hpoApi: { defaults: vi.fn(), options: vi.fn(), create: vi.fn() },
  computeAgentsApi: { list: vi.fn() },
}));

import { computeAgentsApi, hpoApi, runsApi } from '@/api/endpoints';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { BlendDialog, StackDialog } from './TrialActionDialog';

const trials = [
  { id: 't1', model_id: 'lr', metrics: {}, is_best: true, has_artifact: true },
  { id: 't2', model_id: 'rf', metrics: {}, is_best: false, has_artifact: true },
];

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Routes>
          <Route path="*" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const common = {
  open: true,
  onClose: () => {},
  runId: 'r1',
  availableTrials: trials,
  initialSelectedIds: ['t1', 't2'],
  nameOf: (id: string) => id,
  primaryMetric: null,
};

describe('RunDetail blend / stack dialogs use the ensembles API', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(runsApi.createEnsemble).mockResolvedValue({ id: 'new' } as never);
    vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
      task: 'classification',
      blend_methods: [
        { id: 'soft', label: 'Soft voting', description: '' },
        { id: 'hard', label: 'Hard voting', description: '' },
      ],
      meta_learners: [
        { id: 'lr', name: 'Logistic Regression' },
        { id: 'rf', name: 'Random Forest' },
      ],
    } as never);
  });

  it('blend: auto lets the server choose; hard is sent as-is', async () => {
    wrap(<BlendDialog {...common} />);
    await screen.findByRole('button', { name: /^hard$/i });
    await userEvent.click(screen.getByRole('button', { name: /start blending/i }));
    expect(runsApi.createEnsemble).toHaveBeenCalledWith('r1', {
      kind: 'blend',
      trial_ids: ['t1', 't2'],
    });
    await userEvent.click(screen.getByRole('button', { name: /^hard$/i }));
    await userEvent.click(screen.getByRole('button', { name: /start blending/i }));
    expect(runsApi.createEnsemble).toHaveBeenLastCalledWith('r1', {
      kind: 'blend',
      trial_ids: ['t1', 't2'],
      method: 'hard',
    });
  });

  it('blend on regression: no hard/soft choice, averaging copy, method left to the server', async () => {
    vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
      task: 'regression',
      blend_methods: [{ id: 'average', label: 'Average', description: '' }],
      meta_learners: [],
    } as never);
    wrap(<BlendDialog {...common} />);
    expect(await screen.findByText(/averages the predictions/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^hard$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^soft$/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/majority class/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /start blending/i }));
    expect(runsApi.createEnsemble).toHaveBeenCalledWith('r1', {
      kind: 'blend',
      trial_ids: ['t1', 't2'],
    });
  });

  it('stack: offers the server meta-learners and sends meta_learner', async () => {
    wrap(<StackDialog {...common} />);
    await screen.findByRole('option', { name: 'Random Forest' });
    await userEvent.selectOptions(screen.getByRole('combobox'), 'rf');
    await userEvent.click(screen.getByRole('button', { name: /start stacking/i }));
    expect(runsApi.createEnsemble).toHaveBeenCalledWith('r1', {
      kind: 'stack',
      trial_ids: ['t1', 't2'],
      meta_learner: 'rf',
    });
  });
});

describe('EnsembleDialog n_estimators', () => {
  it('clamps both ends and sends a value inside the allowed range', async () => {
    const { clampEstimators, MAX_ESTIMATORS, MIN_ESTIMATORS } = await import('./trialActionLimits');
    expect(clampEstimators(500)).toBe(MAX_ESTIMATORS);
    expect(clampEstimators(1)).toBe(MIN_ESTIMATORS);
    expect(clampEstimators(NaN)).toBe(MIN_ESTIMATORS);
    expect(clampEstimators(12.9)).toBe(12);
  });

  it('typing 500 in the field is clamped to 200 and submitted as 200', async () => {
    const { EnsembleDialog } = await import('./TrialActionDialog');
    (runsApi as unknown as { trialEnsemble: ReturnType<typeof vi.fn> }).trialEnsemble = vi
      .fn()
      .mockResolvedValue({});
    wrap(
      <EnsembleDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="Random Forest" />,
    );
    const input = screen.getByLabelText(/number of estimators/i);
    await userEvent.clear(input);
    await userEvent.type(input, '500');
    expect((input as HTMLInputElement).value).toBe('200');
    await userEvent.click(screen.getByRole('button', { name: /start bagging/i }));
    expect(
      (runsApi as unknown as { trialEnsemble: ReturnType<typeof vi.fn> }).trialEnsemble,
    ).toHaveBeenCalledWith('r1', 't1', { method: 'Bagging', n_estimators: 200 });
  });
});

describe('CalibrateDialog', () => {
  it('explains calibration, defaults to sigmoid and sends the chosen method', async () => {
    const { CalibrateDialog } = await import('./TrialActionDialog');
    const calibrate = vi.fn().mockResolvedValue({});
    (runsApi as unknown as { trialCalibrate: typeof calibrate }).trialCalibrate = calibrate;
    wrap(<CalibrateDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="Random Forest" />);
    expect(screen.getByText(/about 7 in 10 turn out positive/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'About Calibrated probabilities' })).toBeInTheDocument();
    expect(screen.getByLabelText(/Smooth curve/)).toBeChecked();
    await userEvent.click(screen.getByLabelText(/Free-form steps/));
    await userEvent.click(screen.getByRole('button', { name: 'Calibrate' }));
    expect(calibrate).toHaveBeenCalledWith('r1', 't1', { method: 'isotonic' });
  });
});

const DEFAULTS = {
  task: 'classification',
  model_id: 'rf',
  supported: true,
  space: [{ name: 'n_estimators', type: 'int', low: 10, high: 300 }],
  objectives: [{ metric: 'AUC', direction: 'maximize' }],
  sampler: 'tpe',
  folds: 5,
  max_trials: 25,
};
const OPTIONS = {
  samplers: [
    { name: 'tpe', available: true, multi_objective: false },
    { name: 'cmaes', available: false, multi_objective: false },
  ],
  pruners: ['median', 'asha'],
  metrics: [
    { metric: 'AUC', direction: 'maximize' },
    { metric: 'LogLoss', direction: 'minimize' },
  ],
  measured_metrics: [],
  limits: { max_trials: 100, parallelism: 2, timeout_s: 3600, folds: { default: 5, min: 2, max: 10 } },
  defaults: { max_trials: 20, parallelism: 1 },
};

describe('TuneDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(computeAgentsApi.list).mockResolvedValue([]);
  });

  it('runs tuning as an optimization study with the model search space', async () => {
    vi.mocked(hpoApi.defaults).mockResolvedValue(DEFAULTS as never);
    vi.mocked(hpoApi.options).mockResolvedValue(OPTIONS as never);
    vi.mocked(hpoApi.create).mockResolvedValue({ id: 's1' } as never);
    const tune = vi.fn();
    (runsApi as unknown as { trialTune: typeof tune }).trialTune = tune;
    const { TuneDialog } = await import('./TrialActionDialog');
    wrap(
      <TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="rf" task="classification" workspaceId="w1" projectId="p1" />,
    );
    const trials = await screen.findByLabelText('Number of trials');
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Start search' })).toBeEnabled());
    await userEvent.clear(trials);
    await userEvent.type(trials, '40');
    await userEvent.selectOptions(screen.getByLabelText('Early stop'), 'asha');
    expect(screen.getByRole('option', { name: /cmaes/ })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Start search' }));
    expect(hpoApi.create).toHaveBeenCalledWith('p1', {
      source_trial_id: 't1',
      spec: {
        space: DEFAULTS.space,
        objectives: [{ metric: 'AUC', direction: 'maximize' }],
        sampler: { name: 'tpe' },
        pruner: { name: 'asha' },
        budget: { max_trials: 40, parallelism: 1 },
        cv: { folds: 5 },
      },
    });
    expect(tune).not.toHaveBeenCalled();
  });

  it('takes the direction of the chosen goal', async () => {
    vi.mocked(hpoApi.defaults).mockResolvedValue(DEFAULTS as never);
    vi.mocked(hpoApi.options).mockResolvedValue(OPTIONS as never);
    vi.mocked(hpoApi.create).mockResolvedValue({ id: 's1' } as never);
    const { TuneDialog } = await import('./TrialActionDialog');
    wrap(<TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="rf" task="classification" workspaceId="w1" projectId="p1" />);
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Start search' })).toBeEnabled());
    await userEvent.selectOptions(screen.getByLabelText('Goal'), 'LogLoss');
    await userEvent.click(screen.getByRole('button', { name: 'Start search' }));
    const body = vi.mocked(hpoApi.create).mock.calls[0]?.[1] as { spec: { objectives: unknown[] } };
    expect(body.spec.objectives).toEqual([{ metric: 'LogLoss', direction: 'minimize' }]);
  });

  it('keeps the plain random search for models the engine does not cover', async () => {
    vi.mocked(hpoApi.defaults).mockResolvedValue({ ...DEFAULTS, supported: false, space: [] } as never);
    const { TuneDialog } = await import('./TrialActionDialog');
    const tune = vi.fn().mockResolvedValue({});
    (runsApi as unknown as { trialTune: typeof tune }).trialTune = tune;
    wrap(<TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="lr" task="classification" workspaceId="w1" projectId="p1" />);
    expect(screen.getByText(/Automatic: PR-AUC when the class you look for is under 10%/)).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'PR-AUC' })).toBeInTheDocument();
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Start tuning' })).toBeEnabled());
    await userEvent.click(screen.getByRole('button', { name: 'Start tuning' }));
    expect(tune).toHaveBeenCalledWith('r1', 't1', { n_iter: 10 });
    expect(hpoApi.create).not.toHaveBeenCalled();
  });

  it('without a project it falls back to random search', async () => {
    const { TuneDialog } = await import('./TrialActionDialog');
    const tune = vi.fn().mockResolvedValue({});
    (runsApi as unknown as { trialTune: typeof tune }).trialTune = tune;
    wrap(<TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="lr" task="classification" />);
    await userEvent.click(screen.getByRole('button', { name: 'Start tuning' }));
    expect(tune).toHaveBeenCalledWith('r1', 't1', { n_iter: 10 });
    expect(hpoApi.defaults).not.toHaveBeenCalled();
  });
});

  it('edits the search ranges, picks a compute agent and trains the best settings when finished', async () => {
    vi.mocked(hpoApi.defaults).mockResolvedValue(DEFAULTS as never);
    vi.mocked(hpoApi.options).mockResolvedValue(OPTIONS as never);
    vi.mocked(hpoApi.create).mockResolvedValue({ id: 's1' } as never);
    vi.mocked(computeAgentsApi.list).mockResolvedValue([
      { id: 'ag1', name: 'gpu-box', status: 'online', has_gpu: false, revoked: false } as never,
    ]);
    const { TuneDialog } = await import('./TrialActionDialog');
    wrap(<TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="rf" task="classification" workspaceId="w1" projectId="p1" />);
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Start search' })).toBeEnabled());
    const high = screen.getByRole('spinbutton', { name: 'To' });
    await userEvent.clear(high);
    await userEvent.type(high, '120');
    await userEvent.click(await screen.findByRole('radio', { name: /gpu-box/ }));
    await userEvent.click(screen.getByRole('checkbox', { name: /Train the best settings when the study finishes/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Start search' }));
    const body = vi.mocked(hpoApi.create).mock.calls[0]?.[1] as Record<string, unknown> & { spec: { space: unknown[] } };
    expect(body.agent_id).toBe('ag1');
    expect(body.train_best).toBe(true);
    expect(body.spec.space).toEqual([{ name: 'n_estimators', type: 'int', low: 10, high: 120 }]);
  });

  it('will not start while a range is invalid', async () => {
    vi.mocked(hpoApi.defaults).mockResolvedValue(DEFAULTS as never);
    vi.mocked(hpoApi.options).mockResolvedValue(OPTIONS as never);
    const { TuneDialog } = await import('./TrialActionDialog');
    wrap(<TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="rf" task="classification" workspaceId="w1" projectId="p1" />);
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Start search' })).toBeEnabled());
    const low = screen.getByRole('spinbutton', { name: 'From' });
    await userEvent.clear(low);
    await userEvent.type(low, '500');
    expect(screen.getByRole('button', { name: 'Start search' })).toBeDisabled();
    expect(screen.getByRole('alert')).toHaveTextContent('From must be lower than To');
  });

  it('offers no train-when-finished option for several goals', async () => {
    vi.mocked(hpoApi.defaults).mockResolvedValue({
      ...DEFAULTS,
      objectives: [DEFAULTS.objectives[0], { metric: 'latency_ms', direction: 'minimize' }],
    } as never);
    vi.mocked(hpoApi.options).mockResolvedValue(OPTIONS as never);
    const { TuneDialog } = await import('./TrialActionDialog');
    wrap(<TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="rf" task="classification" workspaceId="w1" projectId="p1" />);
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Start search' })).toBeEnabled());
    expect(screen.queryByRole('checkbox', { name: /Train the best settings/ })).not.toBeInTheDocument();
  });
});
