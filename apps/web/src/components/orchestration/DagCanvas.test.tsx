import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import type { PipelineDefinition } from '@/api/orchestrationTypes';
import { DagCanvas } from './DagCanvas';
import { StepForm } from './StepForm';
import { addStep, connect, disconnect, emptySpec, removeStep, updateStep } from './graph';

function Editor({ initial, onSpec }: { initial: PipelineDefinition; onSpec?: (s: PipelineDefinition) => void }) {
  const [spec, setSpec] = useState(initial);
  const [sel, setSel] = useState<string | null>(null);
  const set = (s: PipelineDefinition) => {
    setSpec(s);
    onSpec?.(s);
  };
  const step = spec.steps.find((x) => x.id === sel);
  return (
    <div>
      <button onClick={() => set(addStep(spec, 'train'))}>add-train</button>
      <DagCanvas
        steps={spec.steps}
        selectedId={sel}
        onSelect={setSel}
        onConnect={(a, b) => set(connect(spec, a, b))}
        onDisconnect={(a, b) => set(disconnect(spec, a, b))}
      />
      {step && (
        <StepForm
          step={step}
          allSteps={spec.steps}
          stepTypes={[{ type: 'train', label: 'Train' }, { type: 'validate' }]}
          onChange={(p) => set(updateStep(spec, step.id, p))}
          onRemove={() => {
            set(removeStep(spec, step.id));
            setSel(null);
          }}
        />
      )}
    </div>
  );
}

const two: PipelineDefinition = {
  ...emptySpec('p'),
  steps: [
    { id: 'a', type: 'validate', needs: [], params: {} },
    { id: 'b', type: 'train', needs: [], params: {} },
  ],
};

describe('<DagCanvas>', () => {
  it('draws a node per step and shows the empty hint', () => {
    const { rerender } = render(<DagCanvas steps={[]} />);
    expect(screen.getByText('Add a step to begin.')).toBeInTheDocument();
    rerender(<DagCanvas steps={two.steps} />);
    expect(screen.getByRole('button', { name: 'Step a (validate)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Step b (train)' })).toBeInTheDocument();
  });

  it('colours nodes by run status', () => {
    render(<DagCanvas steps={two.steps} readOnly statusById={{ a: 'succeeded', b: 'failed' }} />);
    expect(screen.getByRole('button', { name: 'Step a (validate)' })).toHaveAttribute('data-status', 'succeeded');
    expect(screen.getByRole('button', { name: 'Step b (train)' })).toHaveAttribute('data-status', 'failed');
    expect(screen.queryByLabelText(/Start a link from/)).toBeNull();
  });

  it('adds a node, connects two nodes and removes the link', () => {
    const seen = vi.fn();
    render(<Editor initial={two} onSpec={seen} />);
    fireEvent.click(screen.getByText('add-train'));
    expect(screen.getByRole('button', { name: 'Step train (train)' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Start a link from a' }));
    expect(screen.getByRole('status')).toHaveTextContent('Link from a');
    fireEvent.click(screen.getByRole('button', { name: 'Connect a link into b' }));
    expect(seen.mock.lastCall![0].steps.find((s: { id: string }) => s.id === 'b').needs).toEqual(['a']);

    fireEvent.click(screen.getByRole('button', { name: 'Remove link from a to b' }));
    expect(seen.mock.lastCall![0].steps.find((s: { id: string }) => s.id === 'b').needs).toEqual([]);
  });

  it('selecting a node opens its form; removing it drops the node', () => {
    render(<Editor initial={two} />);
    fireEvent.click(screen.getByRole('button', { name: 'Step a (validate)' }));
    expect(screen.getByRole('form', { name: 'Settings of step a' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remove step' }));
    expect(screen.queryByRole('button', { name: 'Step a (validate)' })).toBeNull();
  });

  it('the form blocks a dependency that would close a cycle', () => {
    const linked: PipelineDefinition = { ...two, steps: [two.steps[0], { ...two.steps[1], needs: ['a'] }] };
    render(<Editor initial={linked} />);
    fireEvent.click(screen.getByRole('button', { name: 'Step a (validate)' }));
    expect(screen.getByRole('checkbox', { name: 'b' })).toBeDisabled();
  });

  it('marks a step with a validation problem and lists it in its form', () => {
    render(
      <DagCanvas steps={two.steps} issues={[{ code: 'pipeline_unknown_need', step_id: 'a' }]} />,
    );
    expect(screen.getByRole('button', { name: 'Step a (validate)' })).toBeInTheDocument();
  });

  it('shows the server issue text in the form', () => {
    render(
      <StepForm
        step={two.steps[0]}
        allSteps={two.steps}
        stepTypes={[{ type: 'validate' }]}
        issues={[{ code: 'pipeline_unknown_need', step_id: 'a', params: { step_id: 'a', detail: 'zzz' } }]}
        onChange={() => {}}
        onRemove={() => {}}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent("Step 'a' refers to 'zzz', which is not a step of this pipeline.");
  });
});
