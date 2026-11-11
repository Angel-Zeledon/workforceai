import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ParameterField } from './ParameterField';
import type { ModelParameterCard } from '@/api/types';

function param(over: Partial<ModelParameterCard> = {}): ModelParameterCard {
  return {
    name: 'n_estimators',
    kind: 'int',
    default: 100,
    description: 'The number of trees.',
    choices: null,
    minimum: 10,
    maximum: 300,
    required: false,
    group: 'Search space',
    long_description: 'The number of trees in the forest. More is slower.',
    valid_range: 'integer ≥ 1',
    effect: { increase: 'Uses more trees.', decrease: 'Uses fewer trees.' },
    ...over,
  };
}

function setup(p: ModelParameterCard) {
  return render(<ParameterField param={p} value={undefined} hasValue={false} onChange={vi.fn()} />);
}

describe('ParameterField help tooltip', () => {
  it('opens on hover with What / Range / Effect sections', async () => {
    const user = userEvent.setup();
    setup(param());
    expect(screen.queryByRole('tooltip')).toBeNull();
    await user.hover(screen.getByRole('button', { name: 'About n_estimators' }));
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('What it is');
    expect(tip).toHaveTextContent('The number of trees in the forest.');
    expect(tip).toHaveTextContent('Range');
    expect(tip).toHaveTextContent('Allowed: integer ≥ 1');
    expect(tip).toHaveTextContent('Suggested search range 10 – 300');
    expect(tip).toHaveTextContent('Default: 100');
    expect(tip).toHaveTextContent('Increasing: Uses more trees.');
    expect(tip).toHaveTextContent('Decreasing: Uses fewer trees.');
  });

  it('opens on keyboard focus and closes on Escape', async () => {
    const user = userEvent.setup();
    setup(param());
    await user.tab();
    const button = screen.getByRole('button', { name: 'About n_estimators' });
    expect(button).toHaveFocus();
    const tip = await screen.findByRole('tooltip');
    expect(button).toHaveAttribute('aria-describedby', tip.id);
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('omits the Effect section when there is no effect note', async () => {
    const user = userEvent.setup();
    setup(param({ effect: null }));
    await user.hover(screen.getByRole('button', { name: 'About n_estimators' }));
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('What it is');
    expect(tip).not.toHaveTextContent('Effect');
    expect(tip).not.toHaveTextContent('Increasing');
  });

  it('keeps the one-line range and default hint visible', () => {
    setup(param());
    expect(screen.getByText('range 10–300 · default 100')).toBeInTheDocument();
  });
});
