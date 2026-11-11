import { describe, expect, it, vi } from 'vitest';
import { createEvent, fireEvent, render, screen } from '@testing-library/react';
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
    effect: { kind: 'numeric', increase: 'Uses more trees.', decrease: 'Uses fewer trees.' },
    ...over,
  };
}

function setup(p: ModelParameterCard) {
  return render(<ParameterField param={p} value={undefined} hasValue={false} onChange={vi.fn()} />);
}

// jsdom has no PointerEvent, so init props such as pointerType are dropped.
function touchDown(el: Element) {
  const ev = createEvent.pointerDown(el);
  Object.defineProperty(ev, 'pointerType', { value: 'touch' });
  fireEvent(el, ev);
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

  it('shows Options for choice parameters and no Increasing/Decreasing', async () => {
    const user = userEvent.setup();
    setup(
      param({
        name: 'criterion',
        kind: 'enum',
        default: 'gini',
        choices: ['gini', 'entropy'],
        effect: { kind: 'choice', options: { gini: 'Mixed classes.', entropy: 'Unpredictable.' } },
      }),
    );
    await user.hover(screen.getByRole('button', { name: 'About criterion' }));
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('Options');
    expect(tip).toHaveTextContent('gini: Mixed classes.');
    expect(tip).not.toHaveTextContent('Increasing');
  });

  it('shows On / Off for toggles and a Note for notes', async () => {
    const user = userEvent.setup();
    const { unmount } = setup(
      param({
        name: 'bootstrap',
        kind: 'bool',
        default: true,
        effect: { kind: 'toggle', on: 'Resamples rows.', off: 'Uses all rows.' },
      }),
    );
    await user.hover(screen.getByRole('button', { name: 'About bootstrap' }));
    let tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('On / Off');
    expect(tip).toHaveTextContent('On: Resamples rows.');
    expect(tip).toHaveTextContent('Off: Uses all rows.');
    unmount();
    setup(param({ name: 'random_state', effect: { kind: 'note', text: 'Fix it.' } }));
    await user.hover(screen.getByRole('button', { name: 'About random_state' }));
    tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('Note');
    expect(tip).toHaveTextContent('Fix it.');
  });

  it('omits the Allowed line when valid_range is missing', async () => {
    const user = userEvent.setup();
    setup(param({ valid_range: null }));
    await user.hover(screen.getByRole('button', { name: 'About n_estimators' }));
    const tip = await screen.findByRole('tooltip');
    expect(tip).not.toHaveTextContent('Allowed');
    expect(tip).toHaveTextContent('Default: 100');
  });

  it('closes on blur', async () => {
    const user = userEvent.setup();
    setup(param());
    await user.tab();
    await screen.findByRole('tooltip');
    await user.tab();
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('closes on an outside tap', async () => {
    const user = userEvent.setup();
    setup(param());
    await user.hover(screen.getByRole('button', { name: 'About n_estimators' }));
    await screen.findByRole('tooltip');
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('a touch tap opens it and a second tap closes it', () => {
    setup(param());
    const btn = screen.getByRole('button', { name: 'About n_estimators' });
    // Browsers emulate hover and focus around a tap; neither may cancel the toggle.
    touchDown(btn);
    fireEvent.mouseEnter(btn);
    fireEvent.focus(btn);
    fireEvent.click(btn);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
    touchDown(btn);
    fireEvent.click(btn);
    expect(screen.queryByRole('tooltip')).toBeNull();
  });

  it('shows a muted "Only used when" line for conditional parameters', async () => {
    const user = userEvent.setup();
    setup(
      param({
        name: 'learning_rate',
        effect: {
          kind: 'numeric',
          increase: 'Bigger steps.',
          decrease: 'Smaller steps.',
          condition: 'solver is sgd',
        },
      }),
    );
    await user.hover(screen.getByRole('button', { name: 'About learning_rate' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Only used when solver is sgd.');
  });

  it('omits the condition line when there is none', async () => {
    const user = userEvent.setup();
    setup(param());
    await user.hover(screen.getByRole('button', { name: 'About n_estimators' }));
    expect(await screen.findByRole('tooltip')).not.toHaveTextContent('Only used when');
  });

  it('a stray press that never clicks does not block later keyboard focus', async () => {
    const user = userEvent.setup();
    setup(param());
    const btn = screen.getByRole('button', { name: 'About n_estimators' });
    fireEvent.pointerDown(btn);
    fireEvent.pointerCancel(btn);
    await user.tab();
    expect(await screen.findByRole('tooltip')).toBeInTheDocument();
  });
});
