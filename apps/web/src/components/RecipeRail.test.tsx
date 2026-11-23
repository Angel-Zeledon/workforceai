import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { PipelineSpecStep, StepCard } from '@/api/types';
import { RecipeRail, type RecipeRailProps } from './RecipeRail';

const CARDS: StepCard[] = [
  {
    id: 'imputation',
    name: 'Imputation',
    category: 'imputation',
    description: '',
    applicable_dtypes: ['any'],
    param_schema: [],
    changes_columns: false,
  },
  {
    id: 'standard_scaler',
    name: 'Standard scaler',
    category: 'scaling',
    description: '',
    applicable_dtypes: ['numeric'],
    param_schema: [],
    changes_columns: false,
  },
];
const STEPS: PipelineSpecStep[] = [
  { id: 'a', type: 'imputation', columns: ['age', 'fare', 'deck'], params: {}, enabled: true },
  { id: 'b', type: 'standard_scaler', columns: ['age'], params: {}, enabled: false },
];

function renderRail(over: Partial<RecipeRailProps> = {}) {
  const props: RecipeRailProps = {
    steps: STEPS,
    catalogById: new Map(CARDS.map((c) => [c.id, c])),
    dataset: { name: 'titanic.csv', rows: 891, cols: 12 },
    modelSummary: 'Pick an algorithm',
    errorsByStepId: {},
    onAdd: vi.fn(),
    onEdit: vi.fn(),
    onMove: vi.fn(),
    onRemove: vi.fn(),
    onDuplicate: vi.fn(),
    onToggleEnabled: vi.fn(),
    onOpenModel: vi.fn(),
    ...over,
  };
  render(<RecipeRail {...props} />);
  return props;
}

describe('<RecipeRail>', () => {
  it('lays the pipeline out left to right: dataset, steps in order, add, model', () => {
    renderRail();
    const list = screen.getByRole('list', { name: 'Pipeline steps' });
    const items = within(list).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('titanic.csv');
    expect(items[0]).toHaveTextContent('891 rows');
    expect(items[1]).toHaveTextContent('Imputation');
    expect(items[1]).toHaveTextContent('age, fare +1 more');
    expect(items[2]).toHaveTextContent('Standard scaler');
    expect(items[2]).toHaveTextContent('Disabled');
    expect(items[3]).toHaveTextContent('Add step');
    expect(items[4]).toHaveTextContent('Pick an algorithm');
    // Horizontal only: the rail never becomes a vertical scroll trap.
    expect(list.className).toContain('overflow-x-auto');
    expect(list.className).not.toMatch(/overflow-y-(auto|scroll)/);
  });

  it('opens a step, the add flow and the model step', async () => {
    const user = userEvent.setup();
    const props = renderRail();
    await user.click(screen.getByRole('button', { name: 'Edit step 2: Standard scaler' }));
    expect(props.onEdit).toHaveBeenCalledWith('b');
    await user.click(screen.getByRole('button', { name: /add step/i }));
    expect(props.onAdd).toHaveBeenCalled();
    await user.click(screen.getByText('Pick an algorithm'));
    expect(props.onOpenModel).toHaveBeenCalled();
  });

  it('reorders with the arrow buttons, removes, duplicates and toggles', async () => {
    const user = userEvent.setup();
    const props = renderRail();
    expect(screen.getByRole('button', { name: 'Move Imputation earlier' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Move Standard scaler later' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Move Imputation later' }));
    expect(props.onMove).toHaveBeenCalledWith(0, 1);
    await user.click(screen.getByRole('button', { name: 'Remove Imputation' }));
    expect(props.onRemove).toHaveBeenCalledWith('a');
    await user.click(screen.getByRole('button', { name: 'Duplicate Imputation' }));
    expect(props.onDuplicate).toHaveBeenCalledWith('a');
    await user.click(screen.getByRole('button', { name: 'Enable Standard scaler' }));
    expect(props.onToggleEnabled).toHaveBeenCalledWith('b');
    expect(props.onEdit).not.toHaveBeenCalled();
  });

  it('keyboard: arrows move focus between cards, Alt + arrow reorders', async () => {
    const user = userEvent.setup();
    const props = renderRail();
    const first = screen.getByRole('button', { name: 'Edit step 1: Imputation' });
    first.focus();
    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('button', { name: 'Edit step 2: Standard scaler' })).toHaveFocus();
    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('button', { name: /add step/i })).toHaveFocus();
    await user.keyboard('{Home}');
    expect(first).toHaveFocus();
    await user.keyboard('{Alt>}{ArrowRight}{/Alt}');
    expect(props.onMove).toHaveBeenCalledWith(0, 1);
  });

  it('drag a card onto another to reorder', () => {
    const props = renderRail();
    const [a, b] = screen.getAllByTestId('rail-step');
    const data = new Map<string, string>();
    const dataTransfer = {
      setData: (k: string, v: string) => data.set(k, v),
      getData: (k: string) => data.get(k) ?? '',
      get types() {
        return [...data.keys()];
      },
      effectAllowed: '',
      dropEffect: '',
    };
    fireEvent.dragStart(a!, { dataTransfer });
    fireEvent.dragOver(b!, { dataTransfer });
    fireEvent.drop(b!, { dataTransfer });
    expect(props.onMove).toHaveBeenCalledWith(0, 1);
  });

  it('flags a step the last validation rejected', () => {
    renderRail({ errorsByStepId: { a: 'columns [x] do not exist' } });
    expect(screen.getByRole('button', { name: 'Edit step 1: Imputation' })).toHaveAccessibleDescription(
      'columns [x] do not exist',
    );
  });

  it('invites the first step on an empty pipeline', () => {
    renderRail({ steps: [] });
    expect(screen.getByRole('button', { name: /add your first step/i })).toBeInTheDocument();
  });
});
