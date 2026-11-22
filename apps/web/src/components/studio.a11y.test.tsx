/**
 * Keyboard and screen-reader checks for the group B (Studio / experiment
 * setup) accessibility fixes: no nested interactive controls on step cards,
 * named form controls, focusable switches, and the stepper's completed state.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { PipelineSpecStep, SetupParamSchema, StepCard } from '@/api/types';
import { ExperimentConfigForm } from './ExperimentConfigForm';
import { RecipeRail } from './RecipeRail';
import { Stepper } from './Stepper';

const STEP = { id: 's1', type: 'scale', enabled: true, params: { method: 'zscore' }, columns: ['age'] } as unknown as PipelineSpecStep;
const CARD = {
  id: 'scale',
  name: 'Standard scaler',
  description: 'Scales numeric columns to zero mean.',
  category: 'scaling',
  param_schema: [],
} as unknown as StepCard;

function renderRail() {
  const props = {
    steps: [STEP],
    catalogById: new Map([[CARD.id, CARD]]),
    dataset: null,
    modelSummary: 'Pick an algorithm',
    errorsByStepId: {},
    onAdd: vi.fn(),
    onEdit: vi.fn(),
    onMove: vi.fn(),
    onRemove: vi.fn(),
    onDuplicate: vi.fn(),
    onToggleEnabled: vi.fn(),
    onOpenModel: vi.fn(),
  };
  render(<RecipeRail {...props} />);
  return props;
}

describe('RecipeRail step card', () => {
  it('edits through a real, named button', async () => {
    const props = renderRail();
    const edit = screen.getByRole('button', { name: 'Edit step 1: Standard scaler' });
    edit.focus();
    await userEvent.keyboard('{Enter}');
    expect(props.onEdit).toHaveBeenCalledWith('s1');
  });

  it('does not nest the action buttons inside another interactive element', () => {
    renderRail();
    for (const btn of screen.getAllByRole('button')) {
      expect(btn.parentElement?.closest('button, [role="button"]')).toBeNull();
    }
  });

  it('action buttons do not open the step', async () => {
    const props = renderRail();
    await userEvent.click(screen.getByRole('button', { name: 'Remove Standard scaler' }));
    expect(props.onRemove).toHaveBeenCalledWith('s1');
    expect(props.onEdit).not.toHaveBeenCalled();
  });
});

const SCHEMA = {
  task: 'classification',
  groups: ['general'],
  parameters: [
    { name: 'train_size', kind: 'float', default: 0.7, description: 'Share of rows.', choices: null, minimum: 0.5, maximum: 0.95, required: false, group: 'general' },
    { name: 'fold', kind: 'int', default: 10, description: 'Folds.', choices: null, minimum: 2, maximum: 20, required: false, group: 'general' },
    { name: 'fold_strategy', kind: 'choice', default: 'stratifiedkfold', description: 'Splitter.', choices: ['kfold', 'stratifiedkfold'], minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'session_id', kind: 'int', default: null, description: 'Seed.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'use_gpu', kind: 'bool', default: false, description: 'GPU.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'custom_flag', kind: 'bool', default: false, description: 'Future flag.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
    { name: 'custom_text', kind: 'str', default: 'x', description: 'Future text.', choices: null, minimum: null, maximum: null, required: false, group: 'general' },
  ],
} as unknown as SetupParamSchema;

describe('ExperimentConfigForm', () => {
  // The cross-validation / seed / GPU block lives behind <AdvancedSection>.
  beforeEach(() => window.localStorage.setItem('mlflow.advanced.experiment-config', '1'));

  it('names every control', () => {
    render(<ExperimentConfigForm schema={SCHEMA} values={{}} onChange={() => {}} />);
    expect(screen.getByRole('slider', { name: 'Training share' })).toHaveAttribute('aria-valuetext', 'Train 70%, test 30%');
    expect(screen.getByRole('spinbutton', { name: 'Random seed (optional)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Fewer folds' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'More folds' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stratified', pressed: true })).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Use GPU' })).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'custom_flag' })).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'custom_text' })).toBeInTheDocument();
    // Preprocessing cards are toggle buttons; their inner switch is decorative.
    expect(screen.getByRole('button', { name: /Normalize/, pressed: false })).toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: /Normalize/ })).toBeNull();
  });

  it('the GPU switch is reachable and toggles from the keyboard', async () => {
    const onChange = vi.fn();
    render(<ExperimentConfigForm schema={SCHEMA} values={{}} onChange={onChange} />);
    const sw = screen.getByRole('switch', { name: 'Use GPU' });
    sw.focus();
    expect(sw).toHaveFocus();
    await userEvent.keyboard(' ');
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ use_gpu: true }));
  });
});

describe('Stepper', () => {
  it('tells assistive tech which steps are completed', () => {
    render(
      <MemoryRouter>
        <Stepper current="algorithms" />
      </MemoryRouter>,
    );
    expect(screen.getByText('Data').textContent).toContain('(completed)');
    expect(screen.getByText('Transforms').textContent).toContain('(completed)');
    expect(screen.getByText('Algorithms').closest('[aria-current]')).toHaveAttribute('aria-current', 'step');
    expect(screen.getByText('Results').textContent).not.toContain('(completed)');
  });
});
