import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { HpoParam, ModelSelectionEntry, TuningLimits } from '@/api/types';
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
  smartAvailable: boolean,
  initial?: ModelSelectionEntry,
  /** `null`: the model card (and its limits) has not loaded yet. */
  limits: TuningLimits | null = LIMITS,
  hpoSpace?: HpoParam[],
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
        smartAvailable={smartAvailable}
        limits={limits ?? undefined}
        hpoSpace={hpoSpace}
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

describe('AlgorithmTuning: smart search (optimization engine)', () => {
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
    await user.click(document.body); // above the server maximum: clamps on blur
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ tuning: { method: 'random', folds: 4, n_iter: 30 } }),
    );
    await user.hover(screen.getByRole('button', { name: 'About tuning Random Forest' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/64/);
  });

  it('stays inert until the server limits are known', () => {
    setup(true, undefined, null);
    for (const name of ['None', 'Random search', 'Grid search', 'Smart search']) {
      expect(screen.getByRole('radio', { name })).toHaveAttribute('aria-disabled', 'true');
    }
    expect(screen.queryByRole('button', { name: 'About tuning Random Forest' })).not.toBeInTheDocument();
  });

  it('sends the trial budget and timeout with their defaults, then edits', async () => {
    const user = userEvent.setup();
    const { onChange } = setup(true);
    await user.click(screen.getByRole('radio', { name: 'Smart search' }));
    expect(onChange).toHaveBeenLastCalledWith({
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'hpo', folds: 5, n_trials: 20, timeout: 600, sampler: 'tpe' },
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
      tuning: { method: 'hpo', folds: 5, n_trials: 40, timeout: 10, sampler: 'tpe' },
    });
  });

  it('switching back to random search drops the smart-search keys', async () => {
    const user = userEvent.setup();
    const { onChange } = setup(true);
    await user.click(screen.getByRole('radio', { name: 'Smart search' }));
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
      tuning: { method: 'hpo', folds: 5, n_trials: 20, timeout: 600, sampler: 'tpe' },
    });
    await user.hover(screen.getByRole('button', { name: 'About trials' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/1 to\s*200, default 20/);
    await user.unhover(screen.getByRole('button', { name: 'About trials' }));
    await user.hover(screen.getByRole('button', { name: 'About the tuning timeout' }));
    expect(await screen.findByText(/10 to\s*3,600, default 600/)).toBeInTheDocument();
  });

  it('chooses the search method and early stopping', async () => {
    const user = userEvent.setup();
    const { onChange } = setup(true);
    await user.click(screen.getByRole('radio', { name: 'Smart search' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Method' }), 'cmaes');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Early stop' }), 'asha');
    expect(onChange).toHaveBeenLastCalledWith({
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'hpo', folds: 5, n_trials: 20, timeout: 600, sampler: 'cmaes', pruner: 'asha' },
    });
    await user.selectOptions(screen.getByRole('combobox', { name: 'Early stop' }), 'none');
    const last = onChange.mock.calls.at(-1)?.[0] as { tuning: Record<string, unknown> };
    expect(last.tuning.pruner).toBeUndefined();
  });

  it('shows no method or early-stop controls for random search', async () => {
    const user = userEvent.setup();
    setup(true);
    await user.click(screen.getByRole('radio', { name: 'Random search' }));
    expect(screen.queryByRole('combobox', { name: 'Method' })).not.toBeInTheDocument();
  });

  it('keeps showing a stored Bayesian (optuna) selection', () => {
    setup(true, {
      id: 'rf',
      mode: 'auto',
      params: {},
      tuning: { method: 'optuna', folds: 5, n_trials: 20, timeout: 600 },
    });
    expect(screen.getByRole('radio', { name: 'Bayesian' })).toHaveAttribute('aria-checked', 'true');
  });

  it('disables smart search with the reason when the server cannot run it', () => {
    setup(false);
    const radio = screen.getByRole('radio', { name: 'Smart search' });
    expect(radio).toHaveAttribute('aria-disabled', 'true');
    // Disabled options never expose `title` to keyboard or touch users, so the reason is also visible text.
    expect(screen.getByText(/Smart search is not available/)).toBeVisible();
    expect(screen.queryByRole('radio', { name: 'Bayesian' })).not.toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Random search' })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  describe('search ranges', () => {
    const SPACE: HpoParam[] = [
      { name: 'n_estimators', type: 'int', low: 10, high: 300 },
      { name: 'max_depth', type: 'int', low: 2, high: 20 },
    ];
    const HPO = { id: 'rf', mode: 'auto' as const, params: {}, tuning: { method: 'hpo' as const, folds: 5, n_trials: 20, timeout: 600, sampler: 'tpe' } };

    it('offers the model ranges only for smart search', async () => {
      const user = userEvent.setup();
      setup(true, undefined, LIMITS, SPACE);
      expect(screen.queryByTestId('hpo-ranges')).not.toBeInTheDocument();
      await user.click(screen.getByRole('radio', { name: 'Smart search' }));
      expect(screen.getByText('Search ranges (2)')).toBeInTheDocument();
    });

    it('stores the edited ranges in the tuning block and can reset them', async () => {
      const user = userEvent.setup();
      const { onChange } = setup(true, HPO, LIMITS, SPACE);
      await user.click(screen.getByText('Search ranges (2)'));
      const [low] = screen.getAllByRole('spinbutton', { name: 'From' });
      await user.clear(low!);
      await user.type(low!, '50');
      const stored = (onChange.mock.calls.at(-1)?.[0] as { tuning: { space: HpoParam[] } }).tuning;
      expect(stored.space[0]).toMatchObject({ name: 'n_estimators', low: 50, high: 300 });
      expect(screen.getByText('Search ranges (2) (edited)')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: "Use the model's own ranges" }));
      expect((onChange.mock.calls.at(-1)?.[0] as { tuning: Record<string, unknown> }).tuning.space).toBeUndefined();
    });

    it('leaves out a setting the user fixed by hand', () => {
      setup(true, { ...HPO, mode: 'manual', params: { max_depth: 5 } }, LIMITS, SPACE);
      expect(screen.getByText('Search ranges (1)')).toBeInTheDocument();
    });

    it('can leave a setting out of the search', async () => {
      const user = userEvent.setup();
      const { onChange } = setup(true, HPO, LIMITS, SPACE);
      await user.click(screen.getByText('Search ranges (2)'));
      await user.click(screen.getByRole('button', { name: 'Leave max_depth out of the search' }));
      expect((onChange.mock.calls.at(-1)?.[0] as { tuning: { space: HpoParam[] } }).tuning.space.map((p) => p.name)).toEqual(['n_estimators']);
    });
  });
});
