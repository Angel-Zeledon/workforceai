import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Play } from 'lucide-react';
import { Button } from './Button';
import { Card } from './Card';
import { Checkbox } from './Checkbox';
import { SegmentedControl } from './SegmentedControl';
import { Select } from './Select';
import { Slider } from './Slider';
import { Switch } from './Switch';

describe('Button', () => {
  it('renders variants, icon and fires onClick', () => {
    const onClick = vi.fn();
    render(
      <Button variant="primary" icon={Play} onClick={onClick}>
        Train
      </Button>,
    );
    const btn = screen.getByRole('button', { name: 'Train' });
    expect(btn.className).toContain('bg-accent-600');
    expect(btn.querySelector('svg')).not.toBeNull();
    fireEvent.click(btn);
    expect(onClick).toHaveBeenCalledOnce();
  });

  it('does not fire when disabled; ghost variant has no fill', () => {
    const onClick = vi.fn();
    render(
      <Button variant="ghost" disabled onClick={onClick}>
        Skip
      </Button>,
    );
    const btn = screen.getByRole('button', { name: 'Skip' });
    fireEvent.click(btn);
    expect(onClick).not.toHaveBeenCalled();
    expect(btn.className).toContain('bg-transparent');
  });
});

describe('SegmentedControl', () => {
  const options = [
    { value: 'a', label: 'Auto' },
    { value: 'b', label: 'Manual' },
    { value: 'c', label: 'Soon', disabled: true, title: 'Not available yet' },
  ];

  it('marks the selected option and calls onChange', () => {
    const onChange = vi.fn();
    render(<SegmentedControl options={options} value="a" onChange={onChange} />);
    expect(screen.getByRole('radio', { name: 'Auto' })).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(screen.getByRole('radio', { name: 'Manual' }));
    expect(onChange).toHaveBeenCalledWith('b');
  });

  it('disabled options carry a tooltip and ignore clicks', () => {
    const onChange = vi.fn();
    render(<SegmentedControl options={options} value="a" onChange={onChange} />);
    const soon = screen.getByRole('radio', { name: 'Soon' });
    expect(soon).toHaveAttribute('aria-disabled', 'true');
    expect(soon).toHaveAttribute('title', 'Not available yet');
    fireEvent.click(soon);
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe('SegmentedControl keyboard', () => {
  const opts = [
    { value: 'a', label: 'A' },
    { value: 'b', label: 'B', disabled: true, title: 'nope' },
    { value: 'c', label: 'C' },
  ];
  function Seg() {
    const [v, setV] = useState('a');
    return <SegmentedControl options={opts} value={v} onChange={setV} />;
  }

  it('uses roving tabIndex', () => {
    render(<Seg />);
    expect(screen.getByRole('radio', { name: 'A' })).toHaveAttribute('tabindex', '0');
    expect(screen.getByRole('radio', { name: 'B' })).toHaveAttribute('tabindex', '-1');
    expect(screen.getByRole('radio', { name: 'C' })).toHaveAttribute('tabindex', '-1');
  });

  it('arrows move selection and focus, skipping disabled, wrapping', () => {
    render(<Seg />);
    const a = screen.getByRole('radio', { name: 'A' });
    a.focus();
    fireEvent.keyDown(a, { key: 'ArrowRight' });
    const c = screen.getByRole('radio', { name: 'C' });
    expect(c).toHaveAttribute('aria-checked', 'true');
    expect(c).toHaveFocus();
    fireEvent.keyDown(c, { key: 'ArrowRight' });
    expect(screen.getByRole('radio', { name: 'A' })).toHaveFocus();
    fireEvent.keyDown(screen.getByRole('radio', { name: 'A' }), { key: 'ArrowLeft' });
    expect(screen.getByRole('radio', { name: 'C' })).toHaveAttribute('aria-checked', 'true');
  });

  it('Home and End jump to the first and last enabled option', () => {
    render(<Seg />);
    fireEvent.keyDown(screen.getByRole('radio', { name: 'A' }), { key: 'End' });
    expect(screen.getByRole('radio', { name: 'C' })).toHaveAttribute('aria-checked', 'true');
    fireEvent.keyDown(screen.getByRole('radio', { name: 'C' }), { key: 'Home' });
    expect(screen.getByRole('radio', { name: 'A' })).toHaveAttribute('aria-checked', 'true');
  });

  it('has a focus-visible ring class', () => {
    render(<Seg />);
    expect(screen.getByRole('radio', { name: 'A' }).className).toContain('focus-visible:ring-2');
  });
});

describe('Slider extras', () => {
  it('allowOutOfRange accepts values beyond max and rounds in integer mode', () => {
    const onChange = vi.fn();
    render(
      <Slider min={1} max={100} value={50} onChange={onChange} integer allowOutOfRange aria-label="N" />,
    );
    const box = screen.getByLabelText('N value') as HTMLInputElement;
    fireEvent.change(box, { target: { value: '250.4' } });
    fireEvent.blur(box);
    expect(onChange).toHaveBeenCalledWith(250);
    expect(box.value).toBe('250');
  });

  it('keeps the range position clamped for an out-of-range value', () => {
    render(<Slider min={1} max={100} value={250} onChange={() => {}} allowOutOfRange aria-label="N" />);
    expect((screen.getByLabelText('N') as HTMLInputElement).value).toBe('100');
    expect((screen.getByLabelText('N value') as HTMLInputElement).value).toBe('250');
  });

  it('commits on Enter', () => {
    const onChange = vi.fn();
    render(<Slider min={1} max={100} value={10} onChange={onChange} aria-label="N" />);
    const box = screen.getByLabelText('N value') as HTMLInputElement;
    fireEvent.change(box, { target: { value: '33' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(onChange).toHaveBeenCalledWith(33);
  });

  it('disables both inputs', () => {
    render(<Slider min={1} max={100} value={10} onChange={() => {}} disabled aria-label="N" />);
    expect(screen.getByLabelText('N')).toBeDisabled();
    expect(screen.getByLabelText('N value')).toBeDisabled();
  });
});

describe('Switch', () => {
  it('toggles', () => {
    const onChange = vi.fn();
    render(<Switch checked={false} onChange={onChange} aria-label="Auto" />);
    const sw = screen.getByRole('switch', { name: 'Auto' });
    expect(sw).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(sw);
    expect(onChange).toHaveBeenCalledWith(true);
  });
});

describe('Checkbox', () => {
  it('shows a check icon only when checked and toggles', () => {
    const onChange = vi.fn();
    const { rerender } = render(<Checkbox checked={false} onChange={onChange} aria-label="Pick" />);
    const cb = screen.getByRole('checkbox', { name: 'Pick' });
    expect(cb.querySelector('svg')).toBeNull();
    fireEvent.click(cb);
    expect(onChange).toHaveBeenCalledWith(true);
    rerender(<Checkbox checked onChange={onChange} aria-label="Pick" />);
    expect(screen.getByRole('checkbox', { name: 'Pick' }).querySelector('svg')).not.toBeNull();
  });
});

describe('Slider', () => {
  function Harness({ integer }: { integer?: boolean }) {
    const [v, setV] = useState(10);
    return (
      <Slider min={1} max={100} value={v} onChange={setV} integer={integer} aria-label="Depth" />
    );
  }

  it('syncs the range and the number box', () => {
    render(<Harness integer />);
    const range = screen.getByLabelText('Depth') as HTMLInputElement;
    const box = screen.getByLabelText('Depth value') as HTMLInputElement;
    fireEvent.change(range, { target: { value: '42' } });
    expect(box.value).toBe('42');
    fireEvent.change(box, { target: { value: '7' } });
    fireEvent.blur(box);
    expect(range.value).toBe('7');
  });

  it('clamps to range and rounds in integer mode', () => {
    render(<Harness integer />);
    const box = screen.getByLabelText('Depth value') as HTMLInputElement;
    fireEvent.change(box, { target: { value: '500' } });
    fireEvent.blur(box);
    expect(box.value).toBe('100');
    fireEvent.change(box, { target: { value: '3.6' } });
    fireEvent.blur(box);
    expect(box.value).toBe('4');
  });

  it('restores the previous value on invalid input', () => {
    render(<Harness />);
    const box = screen.getByLabelText('Depth value') as HTMLInputElement;
    fireEvent.change(box, { target: { value: '' } });
    fireEvent.blur(box);
    expect(box.value).toBe('10');
  });
});

describe('Select', () => {
  it('reports the chosen value', () => {
    const onChange = vi.fn();
    render(
      <Select
        aria-label="Metric"
        value="acc"
        onChange={onChange}
        options={[
          { value: 'acc', label: 'Accuracy' },
          { value: 'f1', label: 'F1' },
        ]}
      />,
    );
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'f1' } });
    expect(onChange).toHaveBeenCalledWith('f1');
  });
});

describe('Card', () => {
  it('renders header and body slots', () => {
    const { container } = render(<Card header="Random Forest">Body text</Card>);
    expect(container.querySelector('[data-slot="header"]')).toHaveTextContent('Random Forest');
    expect(container.querySelector('[data-slot="body"]')).toHaveTextContent('Body text');
  });

  it('omits the header slot when none is given', () => {
    const { container } = render(<Card>Only body</Card>);
    expect(container.querySelector('[data-slot="header"]')).toBeNull();
  });
});
