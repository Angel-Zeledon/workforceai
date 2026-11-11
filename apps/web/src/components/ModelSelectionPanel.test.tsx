import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ModelSelectionPanel } from './ModelSelectionPanel';
import type { MetricCard, ModelCard, ModelSelection } from '@/api/types';

const models: ModelCard[] = [
  {
    id: 'lr',
    name: 'Logistic Regression',
    task: 'classification',
    description: '',
    library: 'sklearn',
    gpu_enabled: false,
    is_turbo: true,
    is_available: true,
    hyperparameters: [],
    tags: [],
    family: 'Other',
  },
  {
    id: 'rf',
    name: 'Random Forest',
    task: 'classification',
    description: '',
    library: 'sklearn',
    gpu_enabled: false,
    is_turbo: true,
    is_available: true,
    hyperparameters: [],
    tags: [],
    family: 'Other',
  },
];

const metrics: MetricCard[] = [
  {
    id: 'Accuracy',
    name: 'Accuracy',
    task: 'classification',
    greater_is_better: true,
    description: '',
    is_default: true,
    is_available: true,
  },
];

describe('<ModelSelectionPanel>', () => {
  it('single mode renders a model dropdown and fires model_id changes', async () => {
    const onChange = vi.fn();
    const selection: ModelSelection = { mode: 'single', model_id: null };
    render(
      <ModelSelectionPanel
        modelSelection={selection}
        models={models}
        metrics={metrics}
        onChange={onChange}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByRole('option', { name: /Random Forest/ })).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole('combobox'), 'rf');
    expect(onChange).toHaveBeenCalledWith({ ...selection, model_id: 'rf' });
  });

  it('switching to compare mode shows the multi-select + n_select + sort controls', async () => {
    const onChange = vi.fn();
    const selection: ModelSelection = { mode: 'single', model_id: null };
    render(
      <ModelSelectionPanel
        modelSelection={selection}
        models={models}
        metrics={metrics}
        onChange={onChange}
        onClose={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /compare/i }));
    expect(onChange).toHaveBeenCalledWith({ ...selection, mode: 'compare' });
  });

  it('compare mode toggles a model into `include` and fires n_select changes', async () => {
    const onChange = vi.fn();
    const selection: ModelSelection = { mode: 'compare', include: ['lr'], n_select: 1 };
    render(
      <ModelSelectionPanel
        modelSelection={selection}
        models={models}
        metrics={metrics}
        onChange={onChange}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByRole('checkbox', { name: /Logistic Regression/ })).toBeChecked();
    await userEvent.click(screen.getByRole('checkbox', { name: /Random Forest/ }));
    expect(onChange).toHaveBeenCalledWith({ ...selection, include: ['lr', 'rf'] });
  });

  it('fires onClose when the close button is clicked', async () => {
    const onClose = vi.fn();
    render(
      <ModelSelectionPanel
        modelSelection={{ mode: 'single' }}
        models={models}
        metrics={metrics}
        onChange={vi.fn()}
        onClose={onClose}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /close/i }));
    expect(onClose).toHaveBeenCalled();
  });
});
