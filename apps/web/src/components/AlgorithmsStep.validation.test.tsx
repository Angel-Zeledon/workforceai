import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AlgorithmsStep } from './AlgorithmsStep';
import type { ModelCard, ModelSelection, TaskType } from '@/api/types';
import {
  groupColumnCandidates,
  resolveValidation,
  validationProblem,
  withGroupColumn,
} from './ValidationSettings.helpers';

vi.mock('@/api/endpoints', () => ({
  describeApi: { model: () => Promise.resolve(null) },
}));

function card(id: string, task: TaskType): ModelCard {
  return {
    id,
    name: 'Logistic Regression',
    task,
    description: '',
    library: 'sklearn',
    gpu_enabled: false,
    is_turbo: true,
    is_available: true,
    hyperparameters: [],
    tags: [],
    family: 'Linear',
  };
}

const LR: ModelSelection = { mode: 'compare', models: [{ id: 'lr', mode: 'auto', params: {} }] };

function setup(task: TaskType, selection: ModelSelection = LR) {
  const onTrain = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AlgorithmsStep
          task={task}
          models={[card('lr', task)]}
          modelSelection={selection}
          onTrain={onTrain}
          onCancel={vi.fn()}
          groupColumns={['patient', 'region']}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onTrain };
}

describe('AlgorithmsStep cross-validation settings', () => {
  it('shows folds, fold strategy and group column with a "?" explanation each', () => {
    setup('classification');
    expect(screen.getByText('Cross-validation')).toBeInTheDocument();
    expect(screen.getByLabelText('CV folds')).toHaveValue(10);
    expect(screen.getByLabelText('Fold strategy')).toHaveValue('stratifiedkfold');
    expect(screen.getByLabelText('Group column')).toHaveValue('');
    for (const label of [
      'About cross-validation folds',
      'About the fold strategy',
      'About the group column',
    ]) {
      expect(screen.getByRole('button', { name: label })).toBeInTheDocument();
    }
  });

  it('explains what the group column does in its tooltip', async () => {
    setup('regression');
    screen.getByRole('button', { name: 'About the group column' }).focus();
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('stays whole');
    expect(tip).toHaveTextContent('not used as a feature');
  });

  it('offers stratified group k-fold for classification only', () => {
    setup('regression');
    const options = Array.from(
      (screen.getByLabelText('Fold strategy') as HTMLSelectElement).options,
    ).map((o) => o.value);
    expect(options).toEqual(['kfold', 'groupkfold']);
  });

  it('picking a group column switches to a group strategy and is saved on Train', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup('classification');
    await user.selectOptions(screen.getByLabelText('Group column'), 'patient');
    expect(screen.getByLabelText('Fold strategy')).toHaveValue('stratifiedgroupkfold');
    await user.click(screen.getByRole('button', { name: /Train/ }));
    expect(onTrain).toHaveBeenCalledWith(
      expect.objectContaining({
        validation: { fold: 10, fold_strategy: 'stratifiedgroupkfold', fold_groups: 'patient' },
      }),
    );
  });

  it('blocks Train while a group strategy has no group column', async () => {
    const user = userEvent.setup();
    setup('regression');
    await user.selectOptions(screen.getByLabelText('Fold strategy'), 'groupkfold');
    expect(screen.getByRole('alert')).toHaveTextContent('needs a group column');
    expect(screen.getByRole('button', { name: /Train/ })).toBeDisabled();
  });

  it('does not store validation settings the user never touched', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup('regression');
    await user.click(screen.getByRole('button', { name: /Train/ }));
    expect(onTrain.mock.calls[0][0]).not.toHaveProperty('validation');
  });

  it('is hidden for time series', () => {
    setup('time_series');
    expect(screen.queryByText('Cross-validation')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Group column')).not.toBeInTheDocument();
  });
});

describe('ValidationSettings helpers', () => {
  it('clearing the group column moves a group strategy back', () => {
    const grouped = withGroupColumn(resolveValidation(undefined, 'regression'), 'patient', 'regression');
    expect(grouped).toEqual({ fold: 10, fold_strategy: 'groupkfold', fold_groups: 'patient' });
    expect(withGroupColumn(grouped, '', 'regression')).toEqual({ fold: 10, fold_strategy: 'kfold' });
  });

  it('flags a group column without a group strategy', () => {
    expect(
      validationProblem({ fold: 5, fold_strategy: 'kfold', fold_groups: 'patient' }),
    ).toBe('validation.needsGroupStrategy');
    expect(validationProblem({ fold: 5, fold_strategy: 'kfold' })).toBeNull();
  });

  it('never offers the target or a column a step uses', () => {
    expect(
      groupColumnCandidates(['a', 'patient', 'y', 'b'], 'y', [
        { id: 's1', type: 'standard_scaler', columns: ['a'], params: {}, enabled: true },
        { id: 's2', type: 'standard_scaler', columns: ['b'], params: {}, enabled: false },
      ]),
    ).toEqual(['patient', 'b']);
  });
});
