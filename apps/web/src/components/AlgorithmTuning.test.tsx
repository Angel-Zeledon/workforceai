import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ModelSelectionEntry, TuningLimits } from '@/api/types';
import { AlgorithmTuning } from './AlgorithmTuning';

/** What `GET /describe/models/{id}` sends as `tuning_limits`. */
const LIMITS: TuningLimits = {
  max_grid_combinations: 500,
  grid_fallback_iter: 200,
  n_iter: { default: 10, min: 1, max: 200 },
  folds: { default: 5, min: 2, max: 10 },
  n_trials: { default: 20, min: 1, max: 200 },
  timeout_s: { default: 600, min: 10, max: 3600 },
};

function setup(
  bayesianAvailable: boolean,
  initial?: ModelSelectionEntry,
  /** `null`: the model card (and its limits) has not loaded yet. */
  limits: TuningLimits | null = LIMITS,
) {
  const onChange = vi.fn();
  function Harness() {
    const [entry, setEntry] = useState<ModelSelectionEntry>(
      initial ?? { id: 'rf', mode: 'auto', params: {} },
    );
    return (
      <AlgorithmTuning
        name="Random Forest"
        entry={entry}
        disabledReason={null}
        bayesianAvailable={bayesianAvailable}
        limits={limits ?? undefined}
        onChange={(next) => {
          onChange(next);
          setEntry(next);
        }}
      />
    );
  }
  render(<Harness />);
  return { onChange };
}

describe('AlgorithmTuning: Bayesian search', () => {
  it('takes its defaults and ranges from the server limits', async () => {
    const user = userEvent.setup();
    const { onChange } = setup(true, undefined, {
      ...LIMITS,
      max_grid_combinations: 64,
      grid_fallback_iter: 200,
      n_iter: { default: 7, min: 2, max: 30 },
      folds: { default: 4, min: 3, max: 6 },
    });
    await user.click(screen.getByRole('radio', { name: 'Random search' }));
    expect(onChange).toHaveBeenLastCalledWith({
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'random', folds: 4, n_iter: 7 },
    });
    const iters = screen.getByRole('spinbutton', { name: 'Iterations' });
    expect(iters).toHaveAttribute('max', '30');
    await user.clear(iters);
    await user.type(iters, '99');
    await user.tab(); // above the server maximum: clamps on blur
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ tuning: { method: 'random', folds: 4, n_iter: 30 } }),
    );
    await user.hover(screen.getByRole('button', { name: 'About tuning Random Forest' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/64/);
  });

  it('stays inert until the server limits are known', () => {
    setup(true, undefined, null);
    for (const name of ['None', 'Random search', 'Grid search', 'Bayesian']) {
      expect(screen.getByRole('radio', { name })).toHaveAttribute('aria-disabled', 'true');
    }
    expect(screen.queryByRole('button', { name: 'About tuning Random Forest' })).not.toBeInTheDocument();
  });

  it('sends the trial budget and timeout with their defaults, then edits', async () => {
    const user = userEvent.setup();
    const { onChange } = setup(true);
    await user.click(screen.getByRole('radio', { name: 'Bayesian' }));
    expect(onChange).toHaveBeenLastCalledWith({
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'optuna', folds: 5, n_trials: 20, timeout: 600 },
    });
    expect(screen.queryByRole('spinbutton', { name: 'Iterations' })).not.toBeInTheDocument();
    const trials = screen.getByRole('spinbutton', { name: 'Trials' });
    await user.clear(trials);
    await user.type(trials, '40');
    const timeout = screen.getByRole('spinbutton', { name: 'Timeout (s)' });
    await user.clear(timeout);
    await user.type(timeout, '5');
    await user.tab(); // below the minimum: clamps on blur
    expect(onChange).toHaveBeenLastCalledWith({
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'optuna', folds: 5, n_trials: 40, timeout: 10 },
    });
  });

  it('switching back to random search drops the optuna-only keys', async () => {
    const user = userEvent.setup();
    const { onChange } = setup(true);
    await user.click(screen.getByRole('radio', { name: 'Bayesian' }));
    await user.click(screen.getByRole('radio', { name: 'Random search' }));
    expect(onChange).toHaveBeenLastCalledWith({
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'random', folds: 5, n_iter: 10 },
    });
  });

  it('explains trials and timeout with "?" tooltips', async () => {
    const user = userEvent.setup();
    setup(true, {
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'optuna', folds: 5, n_trials: 20, timeout: 600 },
    });
    await user.hover(screen.getByRole('button', { name: 'About trials' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/1 to\s*200, default 20/);
    await user.unhover(screen.getByRole('button', { name: 'About trials' }));
    await user.hover(screen.getByRole('button', { name: 'About the tuning timeout' }));
    expect(await screen.findByText(/10 to\s*3,600, default 600/)).toBeInTheDocument();
  });

  it('disables Bayesian with the reason when the server has no optuna', () => {
    setup(false);
    const radio = screen.getByRole('radio', { name: 'Bayesian' });
    expect(radio).toHaveAttribute('aria-disabled', 'true');
    expect(radio).toHaveAttribute('title', expect.stringMatching(/pycaret-server\[tuning\]/));
    // Disabled options never expose `title` to keyboard or touch users, so the reason is also visible text.
    expect(screen.getByText(/Bayesian search needs optuna/)).toBeVisible();
    expect(screen.getByRole('radio', { name: 'Random search' })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });
});
