import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ListInput, NumberInput } from './DraftInputs';

function Num({ onValue, ...rest }: { onValue: (n: number) => void; min?: number; max?: number; whole?: boolean }) {
  const [v, setV] = useState(100);
  return <NumberInput aria-label="n" value={v} onChange={(n) => { setV(n); onValue(n); }} {...rest} />;
}

function List({ onValue }: { onValue: (v: string[]) => void }) {
  const [v, setV] = useState<string[]>(['a']);
  return <ListInput aria-label="l" value={v} onChange={(x) => { setV(x); onValue(x); }} />;
}

describe('NumberInput', () => {
  it('keeps what is typed: clearing and writing 25 gives 25', async () => {
    const seen = vi.fn();
    render(<Num onValue={seen} min={1} max={100} whole />);
    const box = screen.getByLabelText('n');
    await userEvent.clear(box);
    expect(box).toHaveValue('');
    await userEvent.type(box, '25');
    expect(box).toHaveValue('25');
    expect(seen).toHaveBeenLastCalledWith(25);
  });

  it('accepts a decimal comma', async () => {
    const seen = vi.fn();
    render(<Num onValue={seen} max={1000} />);
    const box = screen.getByLabelText('n');
    await userEvent.clear(box);
    await userEvent.type(box, '0,9');
    expect(box).toHaveValue('0,9');
    expect(seen).toHaveBeenLastCalledWith(0.9);
  });

  it('brings the value into its limits on leaving, and an empty box back to the last value', async () => {
    const seen = vi.fn();
    render(<Num onValue={seen} min={10} max={50} whole />);
    const box = screen.getByLabelText('n');
    await userEvent.clear(box);
    await userEvent.type(box, '900');
    fireEvent.blur(box);
    expect(box).toHaveValue('50');
    expect(seen).toHaveBeenLastCalledWith(50);
    await userEvent.clear(box);
    fireEvent.blur(box);
    expect(box).toHaveValue('50');
  });
});

describe('ListInput', () => {
  it('lets the comma be typed', async () => {
    const seen = vi.fn();
    render(<List onValue={seen} />);
    const box = screen.getByLabelText('l');
    await userEvent.type(box, ', b,c');
    expect(box).toHaveValue('a, b,c');
    expect(seen).toHaveBeenLastCalledWith(['a', 'b', 'c']);
  });

  it('shows a list that changes from outside', () => {
    const { rerender } = render(<ListInput aria-label="l" value={['a']} onChange={() => {}} />);
    rerender(<ListInput aria-label="l" value={['x', 'y']} onChange={() => {}} />);
    expect(screen.getByLabelText('l')).toHaveValue('x, y');
  });
});
