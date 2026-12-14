import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { HpoParam } from '@/api/types';
import { HpoSpaceEditor } from './HpoSpaceEditor';

const SPACE: HpoParam[] = [
  { name: 'C', type: 'float', low: 0.01, high: 10, log: true },
  { name: 'kernel', type: 'categorical', choices: ['rbf', 'linear'] },
];

function setup(rangesOnly: boolean, initial: HpoParam[] = SPACE) {
  const seen = vi.fn();
  function Harness() {
    const [space, setSpace] = useState(initial);
    return (
      <HpoSpaceEditor
        space={space}
        rangesOnly={rangesOnly}
        onChange={(s) => {
          seen(s);
          setSpace(s);
        }}
      />
    );
  }
  render(<Harness />);
  return seen;
}

describe('HpoSpaceEditor ranges only', () => {
  it('shows fixed names and no add or rename controls', () => {
    setup(true);
    expect(screen.getByText('C')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add setting' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Name')).not.toBeInTheDocument();
  });
  it('edits low, high, log scale and choices', async () => {
    const user = userEvent.setup();
    const seen = setup(true);
    const [low, high] = screen.getAllByRole('spinbutton');
    await user.clear(low!);
    await user.type(low!, '0.1');
    await user.clear(high!);
    await user.type(high!, '5');
    await user.click(screen.getByRole('checkbox', { name: /Log scale/ }));
    const last = seen.mock.calls.at(-1)?.[0] as HpoParam[];
    expect(last[0]).toMatchObject({ name: 'C', low: 0.1, high: 5, log: false });
    const choices = screen.getByLabelText('Choices (comma separated)');
    await user.clear(choices);
    await user.type(choices, 'rbf, poly, 3');
    expect((seen.mock.calls.at(-1)?.[0] as HpoParam[])[1]?.choices).toEqual(['rbf', 'poly', 3]);
  });
  it('leaves a setting out of the search', async () => {
    const user = userEvent.setup();
    const seen = setup(true);
    await user.click(screen.getByRole('button', { name: 'Leave kernel out of the search' }));
    expect(seen).toHaveBeenLastCalledWith([SPACE[0]]);
  });
  it('explains each problem next to its setting', async () => {
    const user = userEvent.setup();
    setup(true);
    const [low] = screen.getAllByRole('spinbutton');
    await user.clear(low!);
    await user.type(low!, '50');
    expect(await screen.findByRole('alert')).toHaveTextContent('C: From must be lower than To.');
    await user.clear(low!);
    expect(await screen.findByRole('alert')).toHaveTextContent('enter a number in both From and To');
    await user.type(low!, '0');
    expect(await screen.findByRole('alert')).toHaveTextContent('log scale needs values above 0');
    expect(low).toHaveAttribute('aria-invalid', 'true');
  });
  it('warns about fewer than two choices', async () => {
    const user = userEvent.setup();
    setup(true);
    const choices = screen.getByLabelText('Choices (comma separated)');
    await user.clear(choices);
    await user.type(choices, 'rbf');
    expect(await screen.findByRole('alert')).toHaveTextContent('at least two different choices');
  });
});

describe('HpoSpaceEditor free editing', () => {
  it('adds and removes settings and flags duplicates', async () => {
    const user = userEvent.setup();
    const seen = setup(false, [SPACE[0]!]);
    await user.click(screen.getByRole('button', { name: 'Add setting' }));
    expect((seen.mock.calls.at(-1)?.[0] as HpoParam[]).map((p) => p.name)).toEqual(['C', 'p2']);
    const names = screen.getAllByLabelText('Name');
    await user.clear(names[1]!);
    await user.type(names[1]!, 'C');
    expect(await screen.findByRole('alert')).toHaveTextContent('C appears twice.');
    await user.click(screen.getAllByRole('button', { name: 'Remove' })[1]!);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
