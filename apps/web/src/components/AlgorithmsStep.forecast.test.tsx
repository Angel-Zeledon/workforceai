import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AlgorithmsStep } from './AlgorithmsStep';
import type { ModelCard, ModelSelection, TaskType } from '@/api/types';

vi.mock('@/api/endpoints', () => ({
  describeApi: { model: () => Promise.resolve(null) },
}));

function card(id: string, name: string, task: TaskType): ModelCard {
  return {
    id,
    name,
    task,
    description: '',
    library: 'sktime',
    gpu_enabled: false,
    is_turbo: true,
    is_available: true,
    hyperparameters: [],
    tags: [],
    family: 'Baselines',
  };
}

function setup(
  task: TaskType,
  selection: ModelSelection,
  datasetRows?: number,
  dateCandidates: string[] = [],
) {
  const onTrain = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AlgorithmsStep
          task={task}
          models={[card('naive', 'Naive Forecaster', task)]}
          modelSelection={selection}
          onTrain={onTrain}
          onCancel={vi.fn()}
          datasetRows={datasetRows}
          dateColumns={['month', 'promo']}
          dateCandidates={dateCandidates}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onTrain };
}

const NAIVE: ModelSelection = { mode: 'compare', models: [{ id: 'naive', mode: 'auto', params: {} }] };

describe('AlgorithmsStep forecast settings', () => {
  it('shows horizon, folds and fold strategy with a "?" explanation each for time series', () => {
    setup('time_series', NAIVE);
    expect(screen.getByText('Forecast settings')).toBeInTheDocument();
    expect(screen.getByLabelText('Forecast horizon')).toHaveValue(12);
    expect(screen.getByLabelText('CV folds')).toHaveValue(3);
    expect(screen.getByRole('radiogroup', { name: 'Fold strategy' })).toBeInTheDocument();
    for (const label of [
      'About the forecast horizon',
      'About cross-validation folds',
      'About the fold strategy',
    ]) {
      expect(screen.getByRole('button', { name: label })).toBeInTheDocument();
    }
  });

  it('explains range and effect in the horizon tooltip', async () => {
    setup('time_series', NAIVE);
    screen.getByRole('button', { name: 'About the forecast horizon' }).focus();
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('Range 1 to 500');
    expect(tip).toHaveTextContent('longer horizon needs a longer series');
  });

  it('trains with the edited settings in model_selection.forecast', async () => {
    const { onTrain } = setup('time_series', { ...NAIVE, forecast: { fh: 6 } });
    const fh = screen.getByLabelText('Forecast horizon');
    expect(fh).toHaveValue(6);
    fireEvent.change(fh, { target: { value: '24' } });
    fireEvent.change(screen.getByLabelText('CV folds'), { target: { value: '2' } });
    await userEvent.click(screen.getByRole('radio', { name: 'Sliding' }));
    await userEvent.click(screen.getByRole('button', { name: /Train 1 algorithm/ }));
    expect(onTrain).toHaveBeenCalledWith(
      expect.objectContaining({ forecast: { fh: 24, fold: 2, fold_strategy: 'sliding' } }),
    );
  });

  it('lets the user name the date column (Automatic by default)', async () => {
    const { onTrain } = setup('time_series', NAIVE);
    const date = screen.getByLabelText('Date column');
    expect(date).toHaveValue('');
    expect(screen.getByRole('button', { name: 'About the date column' })).toBeInTheDocument();
    await userEvent.selectOptions(date, 'month');
    await userEvent.click(screen.getByRole('button', { name: /Train 1 algorithm/ }));
    expect(onTrain.mock.calls[0]![0].forecast).toEqual({
      fh: 12,
      fold: 3,
      fold_strategy: 'expanding',
      date_column: 'month',
    });
  });

  it('says rows are taken as time order when no column looks like dates', () => {
    setup('time_series', NAIVE);
    expect(screen.getByTestId('no-date-notice')).toHaveTextContent(
      'No date column: rows are treated as already in time order.',
    );
  });

  it('offers the date-like columns first and asks to pick one when there are several', async () => {
    setup('time_series', NAIVE, undefined, ['month', 'promo']);
    expect(screen.queryByTestId('no-date-notice')).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Several columns look like dates (month, promo)',
    );
    const options = screen.getAllByRole('option').map((o) => o.textContent);
    expect(options.slice(0, 3)).toEqual([
      'Automatic',
      'month (looks like dates)',
      'promo (looks like dates)',
    ]);
    await userEvent.selectOptions(screen.getByLabelText('Date column'), 'month');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('warns and blocks training when the dataset is too short', () => {
    setup('time_series', NAIVE, 30);
    // (3 folds + 1) * 12 + 1 = 49 rows needed.
    expect(screen.getByRole('alert')).toHaveTextContent('need at least 49 rows; this dataset has 30');
    expect(screen.getByRole('button', { name: /Train 1 algorithm/ })).toBeDisabled();
  });

  it('has no forecast settings for other tasks and never sends them', async () => {
    const { onTrain } = setup('anomaly', NAIVE);
    expect(screen.queryByText('Forecast settings')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Train 1 algorithm/ }));
    expect(onTrain.mock.calls[0]![0]).not.toHaveProperty('forecast');
  });
});
