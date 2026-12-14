import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ModelSelectionEntry, TuningLimits } from '@/api/types';
import { AlgorithmTuning, gridCombinations } from './AlgorithmTuning';

const LIMITS: TuningLimits = {
  max_grid_combinations: 500,
  grid_fallback_iter: 200,
  n_iter: { default: 10, min: 1, max: 200 },
  folds: { default: 5, min: 2, max: 10 },
  n_trials: { default: 20, min: 1, max: 200 },
  timeout_s: { default: 600, min: 10, max: 3600 },
};
// The shape of rbfsvm's grid: 10002 combinations in total.
const SIZES = { C: 2, gamma: 3, tol: 1667 };

function setup(entry: ModelSelectionEntry) {
  const onChange = vi.fn();
  function Harness() {
    const [e, setE] = useState(entry);
    return (
      <AlgorithmTuning
        name="SVM - Radial Kernel"
        entry={e}
        disabledReason={null}
        limits={LIMITS}
        gridSizes={SIZES}
        onChange={(n) => {
          onChange(n);
          setE(n);
        }}
      />
    );
  }
  render(<Harness />);
  return { onChange };
}

describe('grid size preview', () => {
  it('multiplies the option counts and skips manual parameters', () => {
    expect(gridCombinations(SIZES, [])).toBe(10002);
    expect(gridCombinations(SIZES, ['tol'])).toBe(6);
  });

  it('warns above the server limit and offers one-click random search', async () => {
    const user = userEvent.setup();
    const { onChange } = setup({
      id: 'rbfsvm',
      mode: 'auto',
      params: {},
      tuning: { method: 'grid', folds: 5 },
    });
    expect(screen.getByRole('alert').textContent).toContain('10,002');
    await user.click(screen.getByRole('button', { name: /Use random search \(200 trials\)/ }));
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        tuning: { method: 'random', folds: 5, n_iter: 200 },
      }),
    );
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows a plain count, no warning, when the grid fits', () => {
    setup({
      id: 'rbfsvm',
      mode: 'manual',
      params: { tol: 0.1 },
      tuning: { method: 'grid', folds: 5 },
    });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByTestId('grid-size').textContent).toContain('6 combinations');
  });
});
