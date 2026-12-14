import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StepParamInput } from './StepParamInput';
import type { StepParameterCard } from '@/api/types';

const mkParam = (
  p: Partial<StepParameterCard> & Pick<StepParameterCard, 'name' | 'kind'>,
): StepParameterCard => ({
  default: null,
  description: '',
  choices: null,
  minimum: null,
  maximum: null,
  required: false,
  group: 'General',
  ...p,
});

describe('<StepParamInput>', () => {
  it('renders a switch for kind: bool', async () => {
    const onChange = vi.fn();
    render(
      <StepParamInput
        param={mkParam({ name: 'with_mean', kind: 'bool', default: true })}
        value={true}
        onChange={onChange}
      />,
    );
    const sw = screen.getByRole('switch');
    expect(sw).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(sw);
    expect(onChange).toHaveBeenCalledWith(false);
  });

  it('renders a number input for kind: int', () => {
    const onChange = vi.fn();
    render(
      <StepParamInput
        param={mkParam({ name: 'n_components', kind: 'int', minimum: 1, maximum: 50 })}
        value={2}
        onChange={onChange}
      />,
    );
    const input = screen.getByRole('spinbutton');
    fireEvent.change(input, { target: { value: '5' } });
    expect(onChange).toHaveBeenCalledWith(5);
  });

  it('renders a <select> for kind: enum', () => {
    render(
      <StepParamInput
        param={mkParam({
          name: 'strategy',
          kind: 'enum',
          choices: ['mean', 'median', 'most_frequent'],
          required: true,
        })}
        value="mean"
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole('option', { name: 'mean' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'median' })).toBeInTheDocument();
  });

  it('renders a single <select> for kind: column', () => {
    render(
      <StepParamInput
        param={mkParam({ name: 'target', kind: 'column' })}
        value={null}
        onChange={vi.fn()}
        columns={['age', 'income']}
      />,
    );
    expect(screen.getByRole('option', { name: 'age' })).toBeInTheDocument();
  });

  it('renders checkboxes for kind: columns and toggles the array value', async () => {
    const onChange = vi.fn();
    render(
      <StepParamInput
        param={mkParam({ name: 'cols', kind: 'columns' })}
        value={['age']}
        onChange={onChange}
        columns={['age', 'income', 'churn']}
      />,
    );
    expect(screen.getByRole('checkbox', { name: 'age' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'income' })).not.toBeChecked();
    await userEvent.click(screen.getByRole('checkbox', { name: 'income' }));
    expect(onChange).toHaveBeenCalledWith(['age', 'income']);
    await userEvent.click(screen.getByRole('checkbox', { name: 'age' }));
    expect(onChange).toHaveBeenCalledWith([]);
  });

  it('shows a fallback message for kind: columns when none are supplied', () => {
    render(
      <StepParamInput
        param={mkParam({ name: 'cols', kind: 'columns' })}
        value={[]}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByText(/no columns available/i)).toBeInTheDocument();
  });

  it('renders a <select> for kind: model_id sourced from modelIds', () => {
    render(
      <StepParamInput
        param={mkParam({ name: 'estimator', kind: 'model_id' })}
        value="rf"
        onChange={vi.fn()}
        modelIds={['lr', 'rf', 'xgboost']}
      />,
    );
    expect(screen.getByRole('option', { name: 'xgboost' })).toBeInTheDocument();
  });

  it('renders a <select> for kind: metric_id sourced from metricIds', () => {
    render(
      <StepParamInput
        param={mkParam({ name: 'sort', kind: 'metric_id' })}
        value="Accuracy"
        onChange={vi.fn()}
        metricIds={['Accuracy', 'AUC']}
      />,
    );
    expect(screen.getByRole('option', { name: 'AUC' })).toBeInTheDocument();
  });

  it('kind: list adds and removes free-form values', async () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <StepParamInput
        param={mkParam({ name: 'stop_words', kind: 'list' })}
        value={[]}
        onChange={onChange}
      />,
    );
    const input = screen.getByPlaceholderText(/type a value/i);
    await userEvent.type(input, 'the{enter}');
    expect(onChange).toHaveBeenCalledWith(['the']);

    rerender(
      <StepParamInput
        param={mkParam({ name: 'stop_words', kind: 'list' })}
        value={['the', 'a']}
        onChange={onChange}
      />,
    );
    expect(screen.getByText('the')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /remove the/i }));
    expect(onChange).toHaveBeenCalledWith(['a']);
  });

  it('falls back to a text input for kind: string / unknown', () => {
    render(
      <StepParamInput
        param={mkParam({ name: 'custom_flag', kind: 'unknown' })}
        value="foo"
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByDisplayValue('foo')).toBeInTheDocument();
  });
});
