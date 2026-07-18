import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StepConfigPanel } from './StepConfigPanel';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard } from '@/api/types';

const scalerCard: StepCard = {
  id: 'standard_scaler',
  name: 'Standard scaler',
  category: 'scaling',
  description: 'Z-score scale numeric columns.',
  applicable_dtypes: ['numeric'],
  param_schema: [
    {
      name: 'with_mean',
      kind: 'bool',
      default: true,
      description: 'Center before scaling.',
      choices: null,
      minimum: null,
      maximum: null,
      required: false,
      group: 'General',
    },
  ],
  changes_columns: false,
};

const columns: DatasetColumn[] = [
  {
    name: 'age',
    dtype: 'int64',
    kind: 'numeric',
    missing: 0,
    missing_pct: 0,
    unique: 40,
    cardinality_pct: 0.4,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: [],
  },
  {
    name: 'city',
    dtype: 'object',
    kind: 'categorical',
    missing: 0,
    missing_pct: 0,
    unique: 5,
    cardinality_pct: 0.05,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: [],
  },
];

const step: PipelineSpecStep = {
  id: 's1',
  type: 'standard_scaler',
  columns: ['age'],
  params: {},
  enabled: true,
};

describe('<StepConfigPanel>', () => {
  it('renders the card name/description, params grouped, and pre-filled defaults', () => {
    render(
      <StepConfigPanel
        step={step}
        card={scalerCard}
        datasetColumns={columns}
        onChangeParams={vi.fn()}
        onChangeColumns={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByText('Standard scaler')).toBeInTheDocument();
    expect(screen.getByText('with_mean')).toBeInTheDocument();
    expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'true');
  });

  it('fires onChangeParams with a merged params object', async () => {
    const onChangeParams = vi.fn();
    render(
      <StepConfigPanel
        step={step}
        card={scalerCard}
        datasetColumns={columns}
        onChangeParams={onChangeParams}
        onChangeColumns={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole('switch'));
    expect(onChangeParams).toHaveBeenCalledWith({ with_mean: false });
  });

  it('renders a checkbox per dataset column, checked to match step.columns', () => {
    render(
      <StepConfigPanel
        step={step}
        card={scalerCard}
        datasetColumns={columns}
        onChangeParams={vi.fn()}
        onChangeColumns={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByRole('checkbox', { name: /age/ })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /city/ })).not.toBeChecked();
  });

  it('flags dtype-mismatched columns but still allows selecting them', async () => {
    const onChangeColumns = vi.fn();
    render(
      <StepConfigPanel
        step={step}
        card={scalerCard}
        datasetColumns={columns}
        onChangeParams={vi.fn()}
        onChangeColumns={onChangeColumns}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByText(/categorical/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: /city/ }));
    expect(onChangeColumns).toHaveBeenCalledWith(['age', 'city']);
  });

  it('"Select all matching" picks only columns matching applicable_dtypes', async () => {
    const onChangeColumns = vi.fn();
    render(
      <StepConfigPanel
        step={{ ...step, columns: [] }}
        card={scalerCard}
        datasetColumns={columns}
        onChangeParams={vi.fn()}
        onChangeColumns={onChangeColumns}
        onClose={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /select all matching/i }));
    expect(onChangeColumns).toHaveBeenCalledWith(['age']);
  });

  it('fires onClose when the close button is clicked', async () => {
    const onClose = vi.fn();
    render(
      <StepConfigPanel
        step={step}
        card={scalerCard}
        datasetColumns={columns}
        onChangeParams={vi.fn()}
        onChangeColumns={vi.fn()}
        onClose={onClose}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /close/i }));
    expect(onClose).toHaveBeenCalled();
  });

  it('shows a warning when the step type is not in the catalog', () => {
    render(
      <StepConfigPanel
        step={{ ...step, type: 'removed_step' }}
        card={undefined}
        datasetColumns={columns}
        onChangeParams={vi.fn()}
        onChangeColumns={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByText(/unknown step type/i)).toBeInTheDocument();
  });
});
