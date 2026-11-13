import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ModelSelectionEntry } from '@/api/types';
import {
  AlgorithmTuning,
  DEFAULT_TUNING_TIMEOUT_S,
  DEFAULT_TUNING_TRIALS,
  TUNING_TIMEOUT_RANGE,
  TUNING_TRIALS_RANGE,
} from './AlgorithmTuning';

function setup(bayesianAvailable: boolean, initial?: ModelSelectionEntry) {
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
  it('mirrors the server limits', () => {
    expect(DEFAULT_TUNING_TRIALS).toBe(20);
    expect(TUNING_TRIALS_RANGE).toEqual({ min: 1, max: 200 });
    expect(DEFAULT_TUNING_TIMEOUT_S).toBe(600);
    expect(TUNING_TIMEOUT_RANGE).toEqual({ min: 10, max: 3600 });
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
    expect(screen.getByRole('radio', { name: 'Random search' })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });
});
