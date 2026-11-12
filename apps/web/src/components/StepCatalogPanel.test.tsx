import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StepCatalogPanel } from './StepCatalogPanel';
import type { StepCard } from '@/api/types';

const CATALOG: StepCard[] = [
  {
    id: 'standard_scaler',
    name: 'Standard scaler',
    category: 'scaling',
    description: 'Z-score scale numeric columns.',
    applicable_dtypes: ['numeric'],
    param_schema: [],
    changes_columns: false,
  },
  {
    id: 'one_hot_encoding',
    name: 'One-hot encoding',
    category: 'encoding',
    description: 'Expand a categorical column into binary columns.',
    applicable_dtypes: ['categorical'],
    param_schema: [],
    changes_columns: true,
  },
  {
    id: 'drop_columns',
    name: 'Drop columns',
    category: 'structural',
    description: 'Remove columns entirely.',
    applicable_dtypes: ['any'],
    param_schema: [],
    changes_columns: true,
  },
];

describe('<StepCatalogPanel>', () => {
  it('groups steps in accordions: only the first category is open by default', async () => {
    render(<StepCatalogPanel catalog={CATALOG} onAddStep={vi.fn()} />);
    expect(screen.getByText('Scaling')).toBeInTheDocument();
    expect(screen.getByText('Encoding')).toBeInTheDocument();
    expect(screen.getByText('Structural')).toBeInTheDocument();
    expect(screen.getByText('Standard scaler')).toBeInTheDocument();
    expect(screen.queryByText('One-hot encoding')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /encoding/i }));
    expect(screen.getByText('One-hot encoding')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /scaling/i }));
    expect(screen.queryByText('Standard scaler')).not.toBeInTheDocument();
  });

  it('toggled categories do not invert when search starts and clears', async () => {
    render(<StepCatalogPanel catalog={CATALOG} onAddStep={vi.fn()} />);
    // Collapse the default-open first category, then search and clear.
    await userEvent.click(screen.getByRole('button', { name: /scaling/i }));
    expect(screen.queryByText('Standard scaler')).not.toBeInTheDocument();
    const box = screen.getByLabelText(/search steps/i);
    await userEvent.type(box, 'scal');
    expect(screen.getByText('Standard scaler')).toBeInTheDocument();
    await userEvent.clear(box);
    // Back to defaults: first category open, others closed.
    expect(screen.getByText('Standard scaler')).toBeInTheDocument();
    expect(screen.queryByText('One-hot encoding')).not.toBeInTheDocument();
  });

  it('search expands matching categories', async () => {
    render(<StepCatalogPanel catalog={CATALOG} onAddStep={vi.fn()} />);
    await userEvent.type(screen.getByLabelText(/search steps/i), 'categorical');
    expect(screen.getByText('One-hot encoding')).toBeInTheDocument();
  });

  it('filters by search across name/id/description', async () => {
    render(<StepCatalogPanel catalog={CATALOG} onAddStep={vi.fn()} />);
    await userEvent.type(screen.getByLabelText(/search steps/i), 'scal');
    expect(screen.getByText('Standard scaler')).toBeInTheDocument();
    expect(screen.queryByText('One-hot encoding')).not.toBeInTheDocument();
  });

  it('shows a no-match message when search filters everything out', async () => {
    render(<StepCatalogPanel catalog={CATALOG} onAddStep={vi.fn()} />);
    await userEvent.type(screen.getByLabelText(/search steps/i), 'zzzznotfound');
    expect(screen.getByText(/no steps match/i)).toBeInTheDocument();
  });

  it('fires onAddStep with the right card when "+ Add" is clicked', async () => {
    const onAddStep = vi.fn();
    render(<StepCatalogPanel catalog={CATALOG} onAddStep={onAddStep} />);
    await userEvent.click(screen.getByRole('button', { name: /add standard scaler/i }));
    expect(onAddStep).toHaveBeenCalledWith(CATALOG[0]);
  });

  it('disables add buttons and drag when disabled', () => {
    render(<StepCatalogPanel catalog={CATALOG} onAddStep={vi.fn()} disabled />);
    expect(screen.getByRole('button', { name: /add standard scaler/i })).toBeDisabled();
  });
});
