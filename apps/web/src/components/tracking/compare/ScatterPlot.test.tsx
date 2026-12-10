import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ScatterPlot } from './ScatterPlot';

const points = [
  { id: 'a', label: 'run a', color: '#111111', x: 0.1, y: 0.8 },
  { id: 'b', label: 'run b', color: '#222222', x: 0.2, y: 0.9 },
  { id: 'c', label: 'run c', color: '#333333', x: 0.3, y: null },
];

const circle = (id: string) => document.querySelector(`circle[data-run-id="${id}"]`)!;

describe('<ScatterPlot>', () => {
  it('draws a point per run that has both values', () => {
    render(<ScatterPlot title="acc / lr" xLabel="lr" yLabel="acc" points={points} />);
    expect(document.querySelectorAll('circle[data-run-id]')).toHaveLength(2);
    expect(circle('c')).toBeNull();
  });

  it('puts larger x to the right and larger y higher', () => {
    render(<ScatterPlot title="acc / lr" xLabel="lr" yLabel="acc" points={points} />);
    expect(Number(circle('b').getAttribute('cx'))).toBeGreaterThan(Number(circle('a').getAttribute('cx')));
    expect(Number(circle('b').getAttribute('cy'))).toBeLessThan(Number(circle('a').getAttribute('cy')));
  });

  it('plots a categorical axis: equal values share a column', () => {
    const cat = [
      { id: 'a', label: 'a', color: '#111', x: 'relu', y: 1 },
      { id: 'b', label: 'b', color: '#222', x: 'tanh', y: 2 },
      { id: 'c', label: 'c', color: '#333', x: 'relu', y: 3 },
    ];
    render(<ScatterPlot title="t" xLabel="act" yLabel="acc" points={cat} />);
    expect(circle('a').getAttribute('cx')).toBe(circle('c').getAttribute('cx'));
    expect(circle('a').getAttribute('cx')).not.toBe(circle('b').getAttribute('cx'));
    expect(screen.getByText('relu', { selector: 'svg text' })).toBeInTheDocument();
    expect(screen.getByText('tanh', { selector: 'svg text' })).toBeInTheDocument();
  });

  it('centres a single value instead of dividing by zero', () => {
    const one = [{ id: 'a', label: 'a', color: '#111', x: 5, y: 5 }];
    render(<ScatterPlot title="t" xLabel="x" yLabel="y" points={one} />);
    expect(Number.isFinite(Number(circle('a').getAttribute('cx')))).toBe(true);
    expect(Number.isFinite(Number(circle('a').getAttribute('cy')))).toBe(true);
  });

  it('reads out the hovered run', () => {
    render(<ScatterPlot title="acc / lr" xLabel="lr" yLabel="acc" points={points} />);
    fireEvent.mouseEnter(circle('b'));
    expect(screen.getByTestId('scatter-readout')).toHaveTextContent('run b');
    fireEvent.mouseLeave(circle('b'));
    expect(screen.queryByTestId('scatter-readout')).toBeNull();
  });

  it('says so when no run has both values', () => {
    render(<ScatterPlot title="t" xLabel="x" yLabel="y" points={[{ id: 'a', label: 'a', color: '#111', x: 1, y: null }]} />);
    expect(screen.getByText('No run has a value for both axes.')).toBeInTheDocument();
  });
});
