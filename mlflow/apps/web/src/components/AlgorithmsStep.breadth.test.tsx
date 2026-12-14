import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ModelSelection } from '@/api/types';
import { AlgorithmBreadthOptions, withBreadth } from './AlgorithmsStep.breadth';
import { selectionFromEntries } from './AlgorithmsStep.helpers';

const neural = vi.fn(async () => ({ available: true, torch: true, keras: false, gpu_image: true }));
vi.mock('@/api/modelBreadth', () => ({
  modelBreadthApi: {
    neural: () => neural(),
    metrics: async () => [
      { id: 'm-cost', name: 'cost_per_error', kind: 'expression', task: 'classification', greater_is_better: false },
      { id: 'm-py', name: 'py_metric', kind: 'python', task: 'any', greater_is_better: true },
      { id: 'm-reg', name: 'reg_only', kind: 'expression', task: 'regression', greater_is_better: true },
    ],
    estimators: async () => [{ id: 'e1', name: 'my_forest', task: 'classification', entrypoint: 'pkg:Forest' }],
  },
}));

const base: ModelSelection = { mode: 'compare', models: [] };

function setup(selection: ModelSelection = base, task: 'classification' | 'regression' | 'clustering' = 'classification') {
  const onChange = vi.fn();
  const view = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <AlgorithmBreadthOptions task={task} workspaceId="w1" selection={selection} onChange={onChange} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onChange, ...view };
}

describe('AlgorithmBreadthOptions', () => {
  it('stores the neural toggle on the model selection', async () => {
    const { onChange } = setup();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Include neural networks' }));
    expect(onChange).toHaveBeenCalledWith({ ...base, neural: true });
  });

  it('lists only the metrics and estimators of this task and stores the picked ids', async () => {
    const { onChange } = setup();
    expect(await screen.findByRole('checkbox', { name: 'cost_per_error' })).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: 'py_metric' })).toBeTruthy();
    expect(screen.queryByRole('checkbox', { name: 'reg_only' })).toBeNull();
    await userEvent.click(screen.getByRole('checkbox', { name: 'cost_per_error' }));
    expect(onChange).toHaveBeenCalledWith({ ...base, custom_metrics: ['m-cost'] });
    await userEvent.click(screen.getByRole('checkbox', { name: 'my_forest' }));
    expect(onChange).toHaveBeenLastCalledWith({ ...base, custom_estimators: ['e1'] });
  });

  it('warns up front that your own code needs a compute agent', async () => {
    setup({ ...base, custom_estimators: ['e1'] });
    expect(await screen.findByRole('note')).toHaveTextContent(/compute agent/i);
  });

  it('says neural networks are missing instead of hiding the toggle', async () => {
    neural.mockResolvedValueOnce({ available: false, torch: false, keras: false, gpu_image: false });
    setup();
    expect(await screen.findByText(/not installed on this server/i)).toBeTruthy();
    expect((screen.getByRole('checkbox', { name: 'Include neural networks' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('renders nothing for tasks it does not apply to', () => {
    const { container } = setup(base, 'clustering');
    expect(container.querySelector('[data-testid="algorithm-breadth"]')).toBeNull();
  });
});

describe('model selection helpers', () => {
  it('removes a key when it is emptied', () => {
    const on = withBreadth(base, 'custom_metrics', ['a']);
    expect(on.custom_metrics).toEqual(['a']);
    expect('custom_metrics' in withBreadth(on, 'custom_metrics', [])).toBe(false);
    expect('neural' in withBreadth(base, 'neural', false)).toBe(false);
  });
  it('keeps the breadth choices when the algorithm entries change', () => {
    const next = selectionFromEntries({ ...base, neural: true, custom_metrics: ['a'], custom_estimators: ['e'] }, []);
    expect(next).toMatchObject({ neural: true, custom_metrics: ['a'], custom_estimators: ['e'] });
    expect('neural' in selectionFromEntries(base, [])).toBe(false);
  });
});
