import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { PipelineStudioCanvas } from './PipelineStudioCanvas';
import type { PipelineSpecStep, StepCard } from '@/api/types';

const scalerCard: StepCard = {
  id: 'standard_scaler',
  name: 'Standard scaler',
  category: 'scaling',
  description: 'Z-score scale numeric columns.',
  applicable_dtypes: ['numeric'],
  param_schema: [],
  changes_columns: false,
};
const oheCard: StepCard = {
  id: 'one_hot_encoding',
  name: 'One-hot encoding',
  category: 'encoding',
  description: 'Expand categoricals.',
  applicable_dtypes: ['categorical'],
  param_schema: [],
  changes_columns: true,
};

const catalogById = new Map<string, StepCard>([
  [scalerCard.id, scalerCard],
  [oheCard.id, oheCard],
]);

const STEPS: PipelineSpecStep[] = [
  { id: 's1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true },
  { id: 's2', type: 'one_hot_encoding', columns: [], params: {}, enabled: false },
];

/** Minimal fake DataTransfer — jsdom doesn't implement one, and the
 *  well-established RTL pattern for testing native HTML5 DnD is to
 *  hand `fireEvent` a plain object with `setData`/`getData`/`types`. */
function fakeDataTransfer(mime: string, value: string) {
  const data: Record<string, string> = { [mime]: value };
  return {
    setData: (k: string, v: string) => {
      data[k] = v;
    },
    getData: (k: string) => data[k] ?? '',
    types: [mime],
    effectAllowed: '',
  };
}

function baseProps() {
  return {
    steps: STEPS,
    catalogById,
    dataset: { name: 'iris.csv', rows: 150, cols: 5 },
    modelSelectionSummary: 'Logistic Regression',
    selectedBlockId: null,
    errorsByStepId: {},
    onSelectBlock: vi.fn(),
    onReorder: vi.fn(),
    onDuplicate: vi.fn(),
    onDelete: vi.fn(),
    onToggleEnabled: vi.fn(),
    onDropNewStep: vi.fn(),
  };
}

describe('<PipelineStudioCanvas>', () => {
  it('renders the dataset node, every step block in order, and the model + result nodes', () => {
    render(<PipelineStudioCanvas {...baseProps()} />);
    expect(screen.getByText('iris.csv')).toBeInTheDocument();
    expect(screen.getByText('150 rows · 5 cols')).toBeInTheDocument();
    const names = screen.getAllByRole('button', { pressed: false }).map((el) => el.getAttribute('aria-label'));
    expect(names).toContain('Standard scaler');
    expect(names).toContain('One-hot encoding');
    expect(screen.getByText('Logistic Regression')).toBeInTheDocument();
    expect(screen.getByText('Result')).toBeInTheDocument();
  });

  it('fires onSelectBlock with the step id when a block is clicked', async () => {
    const props = baseProps();
    render(<PipelineStudioCanvas {...props} />);
    await userEvent.click(screen.getByRole('button', { name: 'Standard scaler' }));
    expect(props.onSelectBlock).toHaveBeenCalledWith('s1');
  });

  it('fires onSelectBlock("model") when the model node is clicked', async () => {
    const props = baseProps();
    render(<PipelineStudioCanvas {...props} />);
    await userEvent.click(screen.getByText('Logistic Regression'));
    expect(props.onSelectBlock).toHaveBeenCalledWith('model');
  });

  it('fires onDuplicate / onDelete / onToggleEnabled without triggering onSelectBlock', async () => {
    const props = baseProps();
    render(<PipelineStudioCanvas {...props} />);
    await userEvent.click(screen.getAllByRole('button', { name: 'Duplicate' })[0]);
    expect(props.onDuplicate).toHaveBeenCalledWith('s1');
    await userEvent.click(screen.getAllByRole('button', { name: 'Delete' })[0]);
    expect(props.onDelete).toHaveBeenCalledWith('s1');
    // s2 is disabled, so its toggle button reads "Enable".
    await userEvent.click(screen.getByRole('button', { name: 'Enable' }));
    expect(props.onToggleEnabled).toHaveBeenCalledWith('s2');
    expect(props.onSelectBlock).not.toHaveBeenCalled();
  });

  it('shows the per-step validation error when present', () => {
    const props = baseProps();
    render(
      <PipelineStudioCanvas {...props} errorsByStepId={{ s1: 'age is not numeric' }} />,
    );
    expect(screen.getByText('age is not numeric')).toBeInTheDocument();
  });

  it('dropping a catalog step MIME onto a block calls onDropNewStep with that index', () => {
    const props = baseProps();
    render(<PipelineStudioCanvas {...props} />);
    const target = screen.getByRole('button', { name: 'One-hot encoding' });
    const dataTransfer = fakeDataTransfer('application/x-pipeline-step', 'pca');
    fireEvent.dragOver(target, { dataTransfer });
    fireEvent.drop(target, { dataTransfer });
    expect(props.onDropNewStep).toHaveBeenCalledWith('pca', 1);
  });

  it('dropping a reorder MIME onto a block calls onReorder(from, to)', () => {
    const props = baseProps();
    render(<PipelineStudioCanvas {...props} />);
    const target = screen.getByRole('button', { name: 'One-hot encoding' });
    const dataTransfer = fakeDataTransfer('application/x-pipeline-reorder', '0');
    fireEvent.dragOver(target, { dataTransfer });
    fireEvent.drop(target, { dataTransfer });
    expect(props.onReorder).toHaveBeenCalledWith(0, 1);
  });

  it('renders modelStatusSlot inside the model block, outside the selector button', async () => {
    const props = baseProps();
    render(
      <PipelineStudioCanvas
        {...props}
        modelStatusSlot={<button type="button">Open full run</button>}
      />,
    );
    const slotButton = screen.getByRole('button', { name: 'Open full run' });
    expect(slotButton).toBeInTheDocument();
    // Nesting it inside the model-selection <button> would be invalid HTML
    // and would make its clicks select the block instead.
    await userEvent.click(slotButton);
    expect(props.onSelectBlock).not.toHaveBeenCalled();
  });

  it('omits the model status area entirely when no slot is given', () => {
    render(<PipelineStudioCanvas {...baseProps()} />);
    expect(screen.queryByText('Open full run')).not.toBeInTheDocument();
  });

  it('shows an empty-state drop zone when there are no steps', () => {
    render(<PipelineStudioCanvas {...baseProps()} steps={[]} />);
    expect(screen.getByText(/drag a step here/i)).toBeInTheDocument();
  });

  it('Move up/Move down buttons give a keyboard-accessible reorder path that calls onReorder', async () => {
    const props = baseProps();
    render(<PipelineStudioCanvas {...props} />);

    // First block: "Move up" is disabled (already at the top), "Move
    // down" is enabled and reorders it against its successor (0 -> 1).
    const moveUpButtons = screen.getAllByRole('button', { name: 'Move up' });
    const moveDownButtons = screen.getAllByRole('button', { name: 'Move down' });
    expect(moveUpButtons[0]).toBeDisabled();
    expect(moveDownButtons[1]).toBeDisabled();

    await userEvent.click(moveDownButtons[0]);
    expect(props.onReorder).toHaveBeenCalledWith(0, 1);
    expect(props.onSelectBlock).not.toHaveBeenCalled();

    await userEvent.click(moveUpButtons[1]);
    expect(props.onReorder).toHaveBeenCalledWith(1, 0);
  });
});
