import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

vi.mock('@/api/endpoints', () => ({
  runsApi: { createEnsemble: vi.fn(), ensembleOptions: vi.fn() },
}));

import { runsApi } from '@/api/endpoints';
import { BlendDialog, StackDialog } from './TrialActionDialog';

const trials = [
  { id: 't1', model_id: 'lr', metrics: {}, is_best: true, has_artifact: true },
  { id: 't2', model_id: 'rf', metrics: {}, is_best: false, has_artifact: true },
];

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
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

describe('TuneDialog', () => {
  it('leaves classification on automatic (PR-AUC / AUC / Accuracy) and explains it', async () => {
    const { TuneDialog } = await import('./TrialActionDialog');
    const tune = vi.fn().mockResolvedValue({});
    (runsApi as unknown as { trialTune: typeof tune }).trialTune = tune;
    wrap(<TuneDialog open onClose={() => {}} runId="r1" trialId="t1" modelLabel="lr" task="classification" />);
    expect(screen.getByText(/Automatic: PR-AUC when the class you look for is under 10%/)).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'PR-AUC' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Start tuning' }));
    expect(tune).toHaveBeenCalledWith('r1', 't1', { n_iter: 10 });
  });
});
