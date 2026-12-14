/**
 * Keyboard and screen-reader checks for the group B (Studio / experiment
 * setup) accessibility fixes: no nested interactive controls on step cards,
 * named form controls, focusable switches, and the stepper's completed state.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { PipelineSpecStep, SetupParamSchema, StepCard } from '@/api/types';
import { ExperimentConfigForm } from './ExperimentConfigForm';
import { StepList } from './StepList';
import { useOpText } from './useOpText';
import { StageList } from './StageBar';

const STEP = { id: 's1', type: 'scale', enabled: true, params: { method: 'zscore' }, columns: ['age'] } as unknown as PipelineSpecStep;
const CARD = {
  id: 'scale',
  name: 'Standard scaler',
  description: 'Scales numeric columns to zero mean.',
  category: 'scaling',
  param_schema: [],
} as unknown as StepCard;

function renderList() {
  const props = {
    steps: [STEP],
    activeStepId: null,
    problems: {},
    unfinished: new Set<string>(),
    onOpen: vi.fn(),
    onMove: vi.fn(),
    onRemove: vi.fn(),
    onDuplicate: vi.fn(),
    onToggleEnabled: vi.fn(),
  };
  const Host = () => <StepList {...props} text={useOpText(new Map([[CARD.id, CARD]]))} />;
  render(<Host />);
  return props;
}

describe('Steps in order', () => {
  it('opens a step through a real, named button', async () => {
    const props = renderList();
    const open = screen.getByRole('button', { name: 'Step 1: Standard scaler. Open it' });
    open.focus();
    await userEvent.keyboard('{Enter}');
    expect(props.onOpen).toHaveBeenCalledWith('s1');
  });

  it('does not nest the menu button inside another interactive element', () => {
    renderList();
    for (const btn of screen.getAllByRole('button')) {
      expect(btn.parentElement?.closest('button, [role="button"]')).toBeNull();
    }
  });

  it('the menu actions do not open the step', async () => {
    const props = renderList();
    await userEvent.click(screen.getByRole('button', { name: 'Options for step 1' }));
    await userEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));
    expect(props.onRemove).toHaveBeenCalledWith('s1');
    expect(props.onOpen).not.toHaveBeenCalled();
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
    expect(screen.getByRole('switch', { name: 'Custom flag' })).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Custom text' })).toBeInTheDocument();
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

describe('Parts of the pipeline', () => {
  it('tells assistive tech where you are and what each part needs', () => {
    render(
      <StageList
        current="models"
        stages={{
          columns: { state: 'done', summary: '2 steps' },
          models: { state: 'todo', summary: 'None chosen' },
          train: { state: 'problem', summary: 'Last run failed' },
          data: { state: 'done', summary: 'd.csv' },
          results: { state: 'todo', summary: 'Train first' },
          deploy: { state: 'todo', summary: 'Train first' },
        }}
        onGo={vi.fn()}
      />,
    );
    expect(screen.getByRole('button', { name: /2\. Columns.*done/ })).not.toHaveAttribute('aria-current');
    expect(screen.getByRole('button', { name: /Algorithms.*You are here/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: /Train.*needs attention/ })).toBeInTheDocument();
  });
});
